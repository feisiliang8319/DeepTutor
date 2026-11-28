"""Source-bound Practice and stage Quiz, without formal placement or promotion.

Selections are shared navigation context. Issued questions and submitted answers
are immutable. Quiz never emits help before submission; Practice can show hints.
"""
from collections import Counter
from functools import lru_cache
from pathlib import Path
from uuid import uuid4
import hashlib
import json
import random
import re
import sqlite3
import time
from urllib.parse import quote
from fastapi import HTTPException
from . import curriculum_catalog as materials, course_taxonomy as taxonomy, grammar_course as grammar
from .content_stock import BLOCKING, norm
from deeptutor.education.storage.sqlite import transaction

BANK = 'assessment-bank'
KINDS = {'checkin': (5, 15), 'daily': (10, 30), 'unit': (15, 45)}


def eligible(row):
    return (row.get('kind') == 'question' and row.get('prompt','').strip()
            and row.get('answer','').strip() and row.get('explanation','').strip()
            and row.get('state') not in {'duplicate','needs_fact_check','needs_repair'}
            and not row.get('duplicate_of') and not materials._hold(row.get('metadata',{}))
            and not (set(row.get('issues',[])) & BLOCKING))


def options(raw):
    if isinstance(raw,dict): return [{'label':str(k),'text':str(v)} for k,v in raw.items()]
    return [{'label':str(v.get('label',chr(65+i))),'text':str(v.get('text',''))} if isinstance(v,dict)
            else {'label':chr(65+i),'text':str(v)} for i,v in enumerate(raw or [])]


def source_question(row, folder, version):
    meta=row.get('metadata',{})
    unit=(meta.get('topic') or meta.get('type') or meta.get('topic_(inferred)') or meta.get('subject') or meta.get('book') or '')
    figures=[]
    for kind,field,bindings in [('original','sha256',[meta.get('original_image')] if meta.get('original_image') else []),
                               ('diagram','code_sha256',meta.get('rendered_diagrams',[])),('source','sha256',meta.get('source_images',[]))]:
        for binding in bindings:
            figures.append({'kind':kind,'key':binding.get(field),'field':binding.get('field','prompt')})
    return {'id':row['id'],'prompt':row['prompt'],'answer':row['answer'],'explanation':row['explanation'],
            'lecture':row.get('lecture',''),'choices':options(row.get('options')),'unit':str(unit),
            'grade':str(row.get('source_grade') or ''),'difficulty':str(row.get('source_difficulty') or ''),
            'library':row['library'],'title':row['title'],'snapshot_id':folder.name,'figures':figures,
            'source_name':Path(row.get('source_path','')).name,'approval':row.get('approval','unreviewed'),
            'reference_href':'/courses?course='+version+'&material='+row['id'],
            **({'grammar_stages':meta['grammar_stages']} if version==grammar.VERSION else {})}


@lru_cache(maxsize=32)
def source_pool(folder_name, library, subject, version, topics=()):
    folder=Path(folder_name);where,args=materials._where(library,subject,topics)
    with materials._db(folder) as db:
        rows=(json.loads(r[0]) for r in db.execute('SELECT data_json FROM records WHERE '+where,args))
        return tuple(source_question(row,folder,version) for row in rows if eligible(row))


def grammar_pool(stock_root):
    pack, folder, _ = grammar.load(stock_root)
    return tuple(source_question(row,folder,grammar.VERSION) for row in pack['records'] if eligible(row) and row['metadata']['practice_mode']=='choice')


def bank_pool(conn, version):
    rows=conn.execute("""SELECT i.*,n.title AS node_title FROM assessment_items i
        JOIN knowledge_nodes n ON n.id=i.knowledge_node_id
        WHERE i.course_version_id=? AND i.status!='retired' AND i.content_scope='BUNDLED'
        AND length(trim(i.prompt))>0 AND length(trim(i.expected_answer))>0 AND length(trim(COALESCE(i.explanation,'')))>0""",(version,))
    return [{'id':r['id'],'prompt':r['prompt'],'answer':r['expected_answer'],'explanation':r['explanation'],
             'lecture':'','choices':options(json.loads(r['choices_json'] or '[]')),'unit':r['node_title'],
             'grade':'','difficulty':str(r['difficulty']),'library':BANK,'title':r['node_title'],
             'snapshot_id':r['content_hash'],'figures':[],'bank_figure':r['figure_spec_id'],
             'source_name':r['explanation_source'] or r['source_ref'],'approval':r['status'],
             'reference_href':'/courses?course='+version} for r in rows]


def outline(pool):
    return {'count':len(pool),**{key:sorted({p[field] for p in pool if p[field]}) for key,field in
                              [('units','unit'),('grades','grade'),('difficulties','difficulty')]}}


def catalog(conn, stock_root, allowed, stage=None):
    folder,summary=materials.stock_snapshot(stock_root)
    output=[]
    for row in conn.execute("SELECT v.id,c.title,c.level,c.subject_key FROM course_versions v JOIN courses c ON c.id=v.course_id WHERE v.status='active' ORDER BY c.title"):
        version=row['id'];meta=taxonomy.describe(conn,version);_,bindings=materials.bindings(conn,version,allowed);sources=[]
        if not meta['stages']:continue
        chosen_stage=stage or meta['stages'][0]
        def scoped(pool):return [q for q in pool if taxonomy.question_in_stage(q,chosen_stage,meta['category'],version)]
        bank=scoped(bank_pool(conn,version))
        if bank: sources.append({'library':BANK,'subject':'',**outline(bank)})
        for source in bindings:
            lib,subject=source['library'],source['subject_filter']
            pool=scoped(grammar_pool(stock_root) if version==grammar.VERSION else source_pool(str(folder),lib,subject,version,source['topics']))
            sources.append({'library':lib,'subject':subject,'ungraded_count':sum(not taxonomy.grade_number(q['grade']) for q in pool),**outline(pool)})
        output.append({'course_version_id':version,'title':taxonomy.DISPLAY_TITLES.get(version,row['title']),'level':row['level'],**meta,
                       'subject_key':row['subject_key'],'sources':sources,
                       'formal_configured':bool(conn.execute('SELECT 1 FROM assessment_courses WHERE course_version_id=?',(version,)).fetchone())})
    return {'taxonomy':taxonomy.tree(),'courses':output,'snapshot_id':summary['snapshot_id'],'quiz_kinds':list(KINDS)}


def validate_selection(conn, stock_root, allowed, selection):
    keys=('course_version_id','library','subject','unit','grade','difficulty','stage','language')
    value={k:str(selection.get(k) or '') for k in keys}
    value=taxonomy.normalize(conn,value)
    courses=catalog(conn,stock_root,allowed,value['stage'])['courses']
    course=next((c for c in courses if c['course_version_id']==value['course_version_id']),None)
    if course is None: raise HTTPException(404,'Course is unavailable')
    source=next((s for s in course['sources'] if s['library']==value['library'] and s['subject']==value['subject']),None)
    if source is None: raise HTTPException(403,'Course source is unavailable')
    for field,plural in [('unit','units'),('grade','grades'),('difficulty','difficulties')]:
        if value[field] and value[field] not in source[plural]: raise HTTPException(400,'Invalid '+field+' for this source')
    return value


def selection(conn, user):
    row=conn.execute('SELECT selection_json,revision FROM learning_selections WHERE user_id=?',(user,)).fetchone()
    return {'selection':json.loads(row[0]) if row else None,'revision':row[1] if row else 0}


def save_selection(conn, user, value, revision):
    with transaction(conn):
        old=selection(conn,user)
        if revision!=old['revision']: raise HTTPException(409,'Course selection changed; reload before saving')
        conn.execute('INSERT INTO learning_selections VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET selection_json=excluded.selection_json,revision=excluded.revision,updated_at=excluded.updated_at',
                     (user,json.dumps(value),revision+1,time.time()))
    return {'selection':value,'revision':revision+1}


def current_quiz(conn, learner):
    return conn.execute("SELECT s.id FROM learning_sessions s LEFT JOIN learning_session_results r ON r.session_id=s.id WHERE s.learner_id=? AND s.purpose='quiz' AND r.session_id IS NULL ORDER BY s.created_at LIMIT 1",(learner,)).fetchone()


def owned(conn, identity, learner):
    row=conn.execute('SELECT * FROM learning_sessions WHERE id=? AND learner_id=?',(identity,learner)).fetchone()
    if row is None: raise HTTPException(404,'Learning session not found')
    return row


def figure_url(row, q, figure):
    url=f"/api/edu/learning-sessions/{row['id']}/images/{q['id']}/{figure['kind']}/{figure['key']}"
    roles={f['field'] for f in q['figures'] if (f['kind'],f['key'])==(figure['kind'],figure['key'])}
    # Existing unambiguous URLs stay compatible; shared keys carry their role.
    if len(roles)>1:url+='?field='+quote(figure['field'],safe='')
    return url


def figure_links(row, q):
    links=[dict(f,url=figure_url(row,q,f)) for f in q['figures']]
    if q.get('bank_figure'): links.append({'field':'prompt','url':'/api/edu/figures/'+q['bank_figure']})
    return links


def public_session(conn, row):
    ended=conn.execute('SELECT * FROM learning_session_results WHERE session_id=?',(row['id'],)).fetchone()
    draft=conn.execute('SELECT * FROM learning_session_drafts WHERE session_id=?',(row['id'],)).fetchone()
    items=[]
    for q in json.loads(row['questions_json']):
        item={k:q[k] for k in ('id','prompt','choices','unit','grade','difficulty','library','title','approval')}
        if q.get('presentation'):item.update({k:q['presentation'][k] for k in ('prompt','choices','unit')})
        item['figures']=[dict(f,url=figure_url(row,q,f)) for f in q['figures'] if f['field']!='explanation']
        if q.get('bank_figure'): item['figure_url']='/api/edu/figures/'+q['bank_figure']
        items.append(item)
    return {'id':row['id'],'purpose':row['purpose'],'course_version_id':row['course_version_id'],
            'course_title':taxonomy.DISPLAY_TITLES.get(row['course_version_id']) or conn.execute('SELECT c.title FROM courses c JOIN course_versions v ON v.course_id=c.id WHERE v.id=?',(row['course_version_id'],)).fetchone()[0],
            'selection':json.loads(row['selection_json']),'items':items,'deadline':row['deadline'],'server_now':time.time(),
            'draft':json.loads(draft['answers_json']) if draft else {},'revision':draft['revision'] if draft else 0,
            'outcome':ended['outcome'] if ended else None,'results':json.loads(ended['results_json']) if ended else None,
            'answers':json.loads(ended['answers_json']) if ended else None}


def create(conn, stock_root, allowed, learner, value, purpose, kind, *, prepare_questions=None):
    value=validate_selection(conn,stock_root,allowed,value)
    if purpose not in {'practice','quiz'} or kind not in KINDS: raise HTTPException(400,'Invalid activity type')
    old=conn.execute('SELECT s.* FROM learning_sessions s LEFT JOIN learning_session_results r ON r.session_id=s.id WHERE s.learner_id=? AND r.session_id IS NULL ORDER BY s.created_at LIMIT 1',(learner,)).fetchone()
    if old: return public_session(conn,old)
    if value['library']==BANK: pool=bank_pool(conn,value['course_version_id'])
    elif value['course_version_id']==grammar.VERSION: pool=grammar_pool(stock_root)
    else:
        folder,_=materials.stock_snapshot(stock_root)
        pool=source_pool(str(folder),value['library'],value['subject'],value['course_version_id'],taxonomy.topics(conn,value['course_version_id'],value['library'],value['subject']))
    meta=taxonomy.describe(conn,value['course_version_id'])
    pool=[q for q in pool if taxonomy.question_in_stage(q,value['stage'],meta['category'],value['course_version_id']) and all(not value[k] or q[k]==value[k] for k in ('unit','grade','difficulty'))]
    unique={}
    for q in pool:
        identity=norm(q['prompt'])
        if value['course_version_id']==grammar.VERSION:
            # Grammar items often share an instruction but have distinct
            # sentences in their options. Keep those real exercises distinct.
            identity=json.dumps([identity,sorted(norm(o['text']) for o in q['choices'])],ensure_ascii=False)
        unique[hashlib.sha256(identity.encode()).hexdigest()]=q
    count,minutes=(5,0) if purpose=='practice' else KINDS[kind]
    if len(unique)<count: raise HTTPException(409,f'This selection has {len(unique)} usable questions; {count} are required. Choose a broader range.')
    selected=random.SystemRandom().sample(list(unique.values()),count)
    # Archive only the issued set, never source_pool/catalog GET enumeration.
    if value['library']!=BANK:
        from .content_resources import archive_record
        archived=[]
        if value['course_version_id']==grammar.VERSION:
            for q in selected:
                original, grammar_folder, _ = grammar.find(stock_root,q['id'])
                if not eligible(original) or source_question(original,grammar_folder,grammar.VERSION)!=q:
                    raise HTTPException(409,'Selected Grammar resource changed; retry selection')
                archived.append(dict(q,resource_ref=archive_record(stock_root,grammar_folder,original)))
        else:
          with materials._db(folder) as source:
            for q in selected:
                raw=source.execute('SELECT data_json FROM records WHERE id=?',(q['id'],)).fetchone()
                if raw is None:raise HTTPException(503,'Selected source is unavailable')
                original=json.loads(raw[0])
                # Detect catalog changes between pool construction and issuance.
                if not eligible(original) or source_question(original,folder,value['course_version_id'])!=q:
                    source_pool.cache_clear()
                    raise HTTPException(409,'Selected source changed; retry selection')
                archived.append(dict(q,resource_ref=archive_record(stock_root,folder,original)))
        selected=archived
    # Translation happens before the write transaction and before the Quiz clock.
    if prepare_questions: selected=prepare_questions(selected,value['language'])
    identity='learn-'+uuid4().hex;now=time.time();saved={**value,'kind':kind}
    with transaction(conn):
        old=conn.execute('SELECT s.* FROM learning_sessions s LEFT JOIN learning_session_results r ON r.session_id=s.id WHERE s.learner_id=? AND r.session_id IS NULL ORDER BY s.created_at LIMIT 1',(learner,)).fetchone()
        if old:return public_session(conn,old)
        conn.execute('INSERT INTO learning_sessions VALUES(?,?,?,?,?,?,?,?)',(identity,learner,value['course_version_id'],purpose,json.dumps(saved),json.dumps(selected),now,now+minutes*60 if minutes else None))
    return public_session(conn,owned(conn,identity,learner))


def validate_answers(row, answers, *, complete=False):
    expected={q['id'] for q in json.loads(row['questions_json'])}
    if not isinstance(answers,dict) or set(answers)-expected or (complete and set(answers)!=expected):
        raise HTTPException(400,'Answers must belong to the entire issued set')
    if any(not isinstance(v,str) or len(v)>20000 for v in answers.values()): raise HTTPException(400,'Invalid answer')


def draft(conn,row,answers,revision):
    validate_answers(row,answers)
    with transaction(conn):
        if conn.execute('SELECT 1 FROM learning_session_results WHERE session_id=?',(row['id'],)).fetchone(): raise HTTPException(409,'Activity already ended')
        if row['deadline'] and time.time()>=row['deadline']: raise HTTPException(409,'Time has expired; submit the saved answers')
        old=conn.execute('SELECT revision FROM learning_session_drafts WHERE session_id=?',(row['id'],)).fetchone()
        if revision!=(old[0] if old else 0): raise HTTPException(409,'Answers changed in another window; reload')
        conn.execute('INSERT INTO learning_session_drafts VALUES(?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET answers_json=excluded.answers_json,revision=excluded.revision,updated_at=excluded.updated_at',(row['id'],json.dumps(answers),revision+1,time.time()))
    return {'revision':revision+1}


def unavailable_now(conn,stock_root,row,q):
    if q['library']==BANK:
        live=conn.execute('SELECT status,content_scope FROM assessment_items WHERE id=?',(q['id'],)).fetchone()
        return not live or live['status']=='retired' or live['content_scope']!='BUNDLED'
    if row['course_version_id']==grammar.VERSION:
        try:
            live, folder, _ = grammar.find(stock_root,q['id'])
        except HTTPException as exc:
            if exc.status_code==404:return True
            raise
        current=source_question(live,folder,grammar.VERSION)
        return not eligible(live) or any(current[k]!=q[k] for k in ('prompt','choices','answer','explanation'))
    folder,_=materials.stock_snapshot(stock_root)
    with materials._db(folder) as db:
        live=db.execute('SELECT data_json FROM records WHERE id=?',(q['id'],)).fetchone()
    return not live or not eligible(json.loads(live[0]))


def submit(conn,stock_root,row,answers,abandon=False):
    with transaction(conn):
        if conn.execute('SELECT 1 FROM learning_session_results WHERE session_id=?',(row['id'],)).fetchone(): return public_session(conn,row)
        validate_answers(row,answers,complete=not abandon)
        if row['deadline'] and time.time()>row['deadline']:
            saved=conn.execute('SELECT answers_json FROM learning_session_drafts WHERE session_id=?',(row['id'],)).fetchone()
            saved=json.loads(saved[0]) if saved else {}
            answers={q['id']:saved.get(q['id'],'') for q in json.loads(row['questions_json'])}
        results=[]
        if not abandon:
            for q in json.loads(row['questions_json']):
                response=answers[q['id']];blocked=unavailable_now(conn,stock_root,row,q)
                expected=norm(q['answer']);resolved=next((o['text'] for o in q['choices'] if o['label']==response),response)
                # Match the source key, not an authoritative mastery judgment.
                choice_key=next((o['label'] for o in q['choices'] if norm(o['text'])==expected or norm(o['label'])==expected),None)
                match=None if blocked else (response==choice_key if choice_key is not None else True if norm(resolved)==expected else None)
                presentation=q.get('presentation') or q
                results.append({'item_id':q['id'],'prompt':presentation['prompt'],'choices':presentation['choices'],'your_response':response,'is_correct':match,
                                'reference_choice_label':None if blocked else choice_key,'correct_answer':None if blocked else q['answer'],'explanation':None if blocked else q['explanation'],
                                'lecture':None if blocked else q['lecture'],'knowledge_point':{'title':presentation['unit']},
                                'explanation_source':q['source_name'],'reference_href':q['reference_href'],
                                'source_withdrawn':bool(blocked),'review_status':'source_reference_not_formal',
                                'figures':figure_links(row,q) if not blocked else []})
        conn.execute('INSERT INTO learning_session_results VALUES(?,?,?,?,?)',(row['id'],'abandoned' if abandon else 'submitted',json.dumps(answers),json.dumps(results),time.time()))
    return public_session(conn,row)


def hint(conn,stock_root,row,identity):
    if row['purpose']!='practice': raise HTTPException(403,'Quiz does not provide hints during assessment')
    q=next((q for q in json.loads(row['questions_json']) if q['id']==identity),None)
    if q is None: raise HTTPException(404,'Question not found')
    if unavailable_now(conn,stock_root,row,q): raise HTTPException(409,'This source is being corrected')
    return {'topic':q['unit'],'hint':q['lecture'] or 'Restate the question, list the known conditions, and try a smaller example. Submit the complete set to compare the source explanation.'}
