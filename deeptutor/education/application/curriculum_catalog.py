"""Connect live, source-bound learning materials to the education catalog.

Only the explicit publish operation writes the course registry. Reading follows
the current immutable stock snapshot; it never changes assessments or evidence.
Source difficulty is not a school grade. Unreviewed and held answers retain
their status even when a reference collection is available for learning.
"""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import sqlite3

from fastapi import HTTPException
from . import course_taxonomy as taxonomy, grammar_course as grammar, family_reviewed
from deeptutor.education.application import stock_reader
from deeptutor.education.storage.sqlite import transaction

# The existing academic course identities stay intact. Cross-grade sources
# carry a scope label, not an invented placement or a claim of grade coverage.
COURSES = (
    ('course-math-g4', 'cv-ccss-g4-1.0.0', 'Grade 4 Math', 'mathematics', 'G4', 'ccss-g4',
     'Grade 4 · Illustrative Mathematics · source lessons and enrichment',
     (('im-g4-full', ''), ('im-g4-u1', ''), ('math-content-review', ''))),
    ('course-hist-apworld', 'cv-hist-apworld-1.0.0', 'AP World History: Modern', 'history', 'AP-HS', 'ap-world-modern',
     'Existing AP World History course; assessment approval remains separate', ()),
    ('course-math-advanced', 'cv-math-advanced-1.0.0', 'Advanced & Competition Mathematics', 'mathematics', 'Advanced', 'math-advanced-competition',
     'Prealgebra, algebra, geometry, number theory, counting and precalculus · source difficulty is not school grade',
     (('math-competition', ''), ('harp-competition', ''))),
    ('course-math-puzzles', 'cv-math-puzzles-1.0.0', 'Mathematical Puzzles & Problem Solving', 'mathematics', 'Enrichment', 'math-problem-solving',
     'Historical puzzle books · original language and units need context', (('historical-puzzle-books', ''),)),
    ('course-science-inquiry', 'cv-science-inquiry-1.0.0', 'Natural Science & Scientific Reasoning', 'science', 'Multi-grade', 'science-inquiry',
     'ScienceQA natural science by source grade and topic; QASC multi-step reasoning',
     (('scienceqa', 'natural science'), ('qasc', ''))),
    ('course-language-skills', 'cv-language-skills-1.0.0', 'Language & Reading Skills', 'language', 'Multi-grade', 'language-skills',
     'Source grades and skills; early-grade material is prerequisite reference', (('scienceqa', 'language science'),)),
    ('course-history-sources', 'cv-history-sources-1.0.0', 'History & Social Studies Sources', 'history', 'Multi-grade', 'history-social-studies',
     'World history to 1500, social studies and primary newspaper excerpts; not equivalent to AP Modern coverage',
     (('scienceqa', 'social science'), ('world-history-1500', ''), ('us-newspapers-primary-source', ''))),
)


COURSES = COURSES + taxonomy.NEW_COURSES


def publish(conn, kb_root: Path, *, actor: str):
    """Idempotently publish bindings for present libraries; no account writes."""
    available = {p.name for p in kb_root.iterdir() if p.is_dir() and (p/'metadata.json').is_file()}
    known = {library for course in COURSES for library, _ in course[7]}
    stamp = datetime.now(timezone.utc).isoformat()
    published = []
    with transaction(conn):
        for cid, vid, title, subject, level, key, note, sources in COURSES:
            bindings = [(lib, filt) for lib, filt in sources if lib in available]
            existing = conn.execute('SELECT course_id,status FROM course_versions WHERE id=?', (vid,)).fetchone()
            if existing and (existing['course_id'] != cid or existing['status'] != 'active'):
                raise HTTPException(409, 'Existing course identity or lifecycle conflicts with material publication')
            payload = json.dumps([cid, vid, key, note, sources], ensure_ascii=False).encode()
            conn.execute('INSERT INTO courses(id,subject_key,title,created_at,level) VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING',
                         (cid, subject, title, stamp, level))
            conn.execute("INSERT INTO course_versions(id,course_id,version,content_hash,status,created_at) VALUES(?,?,?,?,'active',?) ON CONFLICT(id) DO NOTHING",
                         (vid, cid, '1.0.0', hashlib.sha256(payload).hexdigest(), stamp))
            old = conn.execute('SELECT curriculum_key,scope_note FROM course_curricula WHERE course_version_id=?', (vid,)).fetchone()
            if old and (old['curriculum_key'], old['scope_note']) != (key, note):
                raise HTTPException(409, 'An existing curriculum needs an explicit versioned update')
            conn.execute('INSERT INTO course_curricula VALUES(?,?,?,?,?) ON CONFLICT(course_version_id) DO NOTHING', (vid,key,note,stamp,actor))
            for lib, filt in bindings:
                conn.execute('INSERT INTO course_material_sources VALUES(?,?,?) ON CONFLICT DO NOTHING', (vid,lib,filt))
            published.append(vid)
    taxonomy.publish(conn)
    return {'courses': published, 'unmapped_libraries': sorted(available-known)}


def stock_snapshot(root: Path):
    current = stock_reader.snapshot(root)
    if current is None:
        raise HTTPException(503, 'Learning material catalog is unavailable')
    return current


def _db(folder):
    db = sqlite3.connect((folder/'catalog.sqlite3').as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return db


def _where(library, subject_filter, topics=()):
    where, args = 'library=?', [library]
    if subject_filter:
        where += " AND json_extract(data_json,'$.metadata.subject')=?"
        args.append(subject_filter)
    if topics:
        field="COALESCE(json_extract(data_json,'$.metadata.topic'),json_extract(data_json,'$.metadata.\"topic_(inferred)\"'))"
        where += " AND "+field+" IN ("+",".join("?" for _ in topics)+")"; args.extend(topics)
    return where, args


def _unit_expr(library):
    if library.startswith('im-g4'):
        return "COALESCE('Unit ' || json_extract(data_json,'$.metadata.lesson_brief.unit'), 'Lesson references')"
    fields = {'math-competition':'type', 'harp-competition':'subject', 'scienceqa':'topic',
              'qasc':'topic_(inferred)', 'historical-puzzle-books':'book'}
    if library in fields:
        return f"COALESCE(NULLIF(json_extract(data_json,'$.metadata.{fields[library]}'),''),'Teaching references')"
    if library == 'us-newspapers-primary-source':
        return "COALESCE(substr(json_extract(data_json,'$.metadata.published'),1,4),'Historical sources')"
    return "'World History to 1500'"


@lru_cache(maxsize=96)
def _source_outline(folder_name, library, subject_filter, topics=()):
    folder = Path(folder_name)
    where, args = _where(library, subject_filter, topics)
    with _db(folder) as db:
        units = [dict(r) for r in db.execute(f'SELECT {_unit_expr(library)} AS title,count(*) AS records FROM records WHERE {where} GROUP BY 1 ORDER BY 1', args)]
        grades = [dict(r) for r in db.execute(f"SELECT json_extract(data_json,'$.source_grade') AS grade,count(*) AS records FROM records WHERE {where} GROUP BY 1 ORDER BY 1", args)]
    return {'record_count':sum(u['records'] for u in units),'units':units,'grades':grades}


def _library_dir(kb_root, library):
    # Library identifiers come from operator-created bindings, never a path.
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',library):
        raise HTTPException(503, 'Invalid course source binding')
    folder = kb_root/library
    if folder.is_symlink() or not folder.resolve().is_relative_to(kb_root.resolve()) or not folder.is_dir():
        raise HTTPException(503, 'A published material library is unavailable')
    return folder


def _documents(kb_root, library):
    folder = _library_dir(kb_root,library)
    raw = folder/'raw'
    if raw.is_symlink() or not raw.resolve().is_relative_to(folder.resolve()):
        raise HTTPException(503, 'Unsafe material source directory')
    if not raw.is_dir():
        return []
    return [{'id':p.name,'title':p.stem,'bytes':p.stat().st_size} for p in sorted(raw.iterdir())
            if not p.is_symlink() and p.is_file() and p.suffix.lower() in {'.md','.txt'}]


def bindings(conn, version, allowed):
    course = conn.execute("SELECT c.title,v.id AS course_version_id FROM courses c JOIN course_versions v ON v.course_id=c.id WHERE v.id=? AND v.status='active'", (version,)).fetchone()
    if course is None:
        raise HTTPException(404, 'Course not found')
    sources = [dict(r) for r in conn.execute('SELECT library,subject_filter FROM course_material_sources WHERE course_version_id=? ORDER BY library,subject_filter', (version,))]
    return dict(course), [{**r,'topics':taxonomy.topics(conn,version,r['library'],r['subject_filter'])} for r in sources if allowed is None or r['library'] in allowed]


def catalog(conn, stock_root, kb_root, allowed):
    folder, summary = stock_snapshot(stock_root)
    updated_at=summary['created_at']
    reviewed_release = family_reviewed.release(stock_root)
    stock_libraries = {s['library'] for s in summary['libraries']}
    output = []
    for r in conn.execute("SELECT v.id AS course_version_id,c.title,c.subject_key,c.level,x.curriculum_key,x.scope_note,x.published_at FROM course_versions v JOIN courses c ON c.id=v.course_id LEFT JOIN course_curricula x ON x.course_version_id=v.id WHERE v.status='active' ORDER BY CASE WHEN c.subject_key='mathematics' THEN 0 ELSE 1 END,c.title"):
        row = dict(r)
        row.update(taxonomy.describe(conn,row['course_version_id']))
        row['title']=taxonomy.DISPLAY_TITLES.get(row['course_version_id'],row['title'])
        _, sources = bindings(conn,row['course_version_id'],allowed)
        material_sources = []
        for source in sources:
            lib = source['library']
            if reviewed_release and lib in reviewed_release[1]['counts']:
                updated_at=max(updated_at,reviewed_release[1]['created_at'])
            path = _library_dir(kb_root,lib)
            try:
                metadata = json.loads((path/'metadata.json').read_text())
            except (OSError, ValueError):
                raise HTTPException(503, 'Published material metadata is unavailable') from None
            detail = _source_outline(str(folder),lib,source['subject_filter'],source['topics']) if lib in stock_libraries else {'record_count':0,'units':[],'grades':[]}
            if row['course_version_id'] == grammar.VERSION:
                detail = grammar.outline(stock_root)
            # Documents supplement the typed stock only for a library not in it.
            # Do not expose a whole mixed-subject source around a course filter.
            docs = _documents(kb_root,lib) if lib not in stock_libraries else []
            material_sources.append({**source,**detail,'documents':docs,'updated_at':metadata.get('last_updated'),'review_status':'reference_pending_review'})
        if row['course_version_id'] == grammar.VERSION and sources:
            pack, _, _ = grammar.load(stock_root)
            updated_at=max(updated_at,pack['created_at'])
            row['knowledge_points'] = pack['knowledge_points']
            row['grammar_sources'] = pack['source_links']
            row['coverage_complete'] = False
        row['sources'] = material_sources
        row['material_count'] = sum(s['record_count']+len(s['documents']) for s in material_sources)
        row['assessment_published'] = conn.execute("SELECT count(*) FROM assessment_items WHERE course_version_id=? AND status='production'", (row['course_version_id'],)).fetchone()[0]
        row['assessment_configured'] = bool(conn.execute('SELECT 1 FROM assessment_courses WHERE course_version_id=?',(row['course_version_id'],)).fetchone())
        # A course title alone does not grant access to any attached resource.
        row['access'] = 'available' if sources else 'no_materials_assigned'
        output.append(row)
    # STEM views reuse the same sources; total materials count unique bindings.
    groups={}
    docs=set()
    for course in output:
        for source in course['sources']:
            key=(source['library'],source['subject_filter'])
            groups[key]=max(groups.get(key,0),source['record_count'])
            docs.update((source['library'],d['id']) for d in source['documents'])
    return {'taxonomy':taxonomy.tree(),'courses':output,'snapshot_id':summary['snapshot_id'],'updated_at':updated_at,
            'material_count':sum(groups.values())+len(docs),'review_status':'reference_pending_review'}


def _authorized_source(conn, version, library, subject_filter, allowed):
    course, sources = bindings(conn,version,allowed)
    if not any(s['library']==library and s['subject_filter']==subject_filter for s in sources):
        raise HTTPException(403, 'This course material has not been assigned to this account')
    return course


def records(conn, stock_root, *, version, library, subject_filter, allowed, page=0, q='', unit='', grade='', stage=None):
    _authorized_source(conn,version,library,subject_filter,allowed)
    if not 0<=page<=10000 or len(q)>200 or len(unit)>200 or len(grade)>30:
        raise HTTPException(400, 'Invalid material filter')
    if version == grammar.VERSION:
        if stage is not None and stage not in taxonomy.STAGES:
            raise HTTPException(400,'Invalid school stage')
        return grammar.records(stock_root,page=page,q=q,unit=unit,grade=grade,stage=stage)
    folder, summary = stock_snapshot(stock_root)
    where, args = _where(library,subject_filter,taxonomy.topics(conn,version,library,subject_filter))
    if stage is not None:
        if stage not in taxonomy.STAGES:raise HTTPException(400,'Invalid school stage')
        bounds=taxonomy.STAGES[stage]['grades']
        number="CAST(replace(replace(replace(lower(COALESCE(json_extract(data_json,'$.source_grade'),'')),'grade',''),'g',''),' ','') AS INTEGER)"
        where += ' AND ('+number+'=0 OR '+number+' BETWEEN ? AND ?)';args.extend([bounds[0],bounds[-1]])
    if unit:
        where += f' AND {_unit_expr(library)}=?'; args.append(unit)
    if grade:
        where += " AND json_extract(data_json,'$.source_grade')=?"; args.append(grade)
    with closing(_db(folder)) as db:
        try:
            if q.strip():
                term = q.strip()
                match = "instr(lower(COALESCE(json_extract(data_json,'$.title'),'') || ' ' || COALESCE(json_extract(data_json,'$.prompt'),'')),lower(?))>0"
                args.append(term)
                current = family_reviewed.release(stock_root)
                if current is not None:
                    review_folder, _ = current
                    # Bind this search to the same verified immutable release. Use
                    # EXISTS so each source row is counted once before pagination.
                    review_uri = (review_folder/'reviews.sqlite3').as_uri()+'?mode=ro&immutable=1'
                    db.execute('ATTACH DATABASE ? AS family_search', (review_uri,))
                    def checked_match(source_json, source_sha256, review_json):
                        family_reviewed.checked_review(json.loads(source_json), source_sha256, review_json)
                        return 1
                    db.create_function('checked_review_match', 3, checked_match)
                    match += " OR EXISTS (SELECT 1 FROM family_search.reviews AS reviewed WHERE reviewed.id=records.id AND instr(lower(COALESCE(json_extract(reviewed.data_json,'$.title'),'') || ' ' || COALESCE(json_extract(reviewed.data_json,'$.prompt'),'')),lower(?))>0 AND checked_review_match(records.data_json,reviewed.source_sha256,reviewed.data_json)=1)"
                    args.append(term)
                where += ' AND ('+match+')'
            total = db.execute(f'SELECT count(*) FROM records WHERE {where}',args).fetchone()[0]
            values = db.execute(f'SELECT data_json FROM records WHERE {where} ORDER BY rowid LIMIT 20 OFFSET ?',[*args,page*20]).fetchall()
        except sqlite3.Error:
            raise HTTPException(503, 'Learning material search requires operator verification') from None
    items = []
    for value in values:
        row = json.loads(value[0])
        items.append({k:row.get(k) for k in ('id','title','kind','source_grade','source_difficulty','state','approval')}
                     | {'preview':row.get('prompt','')[:300]} | family_reviewed.brief(stock_root,row))
    return {'items':items,'total':total,'page':page,'snapshot_id':summary['snapshot_id']}


def _record(conn, stock_root, version, identity, allowed):
    if not re.fullmatch(r'[a-f0-9]{64}',identity):
        raise HTTPException(400, 'Invalid material identity')
    _, sources = bindings(conn,version,allowed)
    if version == grammar.VERSION:
        _authorized_source(conn,version,grammar.LIBRARY,grammar.SUBJECT,allowed)
        return grammar.find(stock_root,identity)
    folder, summary = stock_snapshot(stock_root)
    with _db(folder) as db:
        value = db.execute('SELECT data_json FROM records WHERE id=?',(identity,)).fetchone()
    if value is None:
        raise HTTPException(404,'Material not found')
    row = json.loads(value[0])
    if not any(s['library']==row['library'] and (not s['subject_filter'] or s['subject_filter']==row.get('metadata',{}).get('subject')) and (not s['topics'] or (row.get('metadata',{}).get('topic') or row.get('metadata',{}).get('topic_(inferred)')) in s['topics']) for s in sources):
        raise HTTPException(403,'This material is outside your assigned course')
    return row, folder, summary


def _hold(metadata):
    """Preserve both ScienceQA and mathematical source-defect hold contracts."""
    if not isinstance(metadata,dict):
        return None
    if metadata.get('status') in {'answer_on_hold','on_hold','source_hold'}:
        return metadata.get('reason_zh') or metadata.get('reason_en') or metadata.get('reason') or 'Source answer is on hold'
    if metadata.get('source_hold_reason'):
        return str(metadata['source_hold_reason'])
    for value in metadata.values():
        if isinstance(value,dict):
            found = _hold(value)
            if found:
                return found
    return None


def record(conn, stock_root, *, version, identity, allowed):
    row, folder, summary = _record(conn,stock_root,version,identity,allowed)
    reviewed = family_reviewed.detail(stock_root,row,summary['snapshot_id'])
    if reviewed is not None:
        for field in ('prompt','answer','explanation'):
            if reviewed.get(field):reviewed[field]=reviewed[field].replace('{course_version}',version)
        return reviewed
    metadata = row.get('metadata',{})
    hold = _hold(metadata) or ('Source facts or reasoning require correction' if row.get('state')=='needs_fact_check' else None)
    fields = ('id','library','title','kind','prompt','options','lecture','source_grade','source_difficulty','state','approval','issues','rights')
    result = {k:row.get(k) for k in fields}
    result.update(answer=None if hold else row.get('answer'),explanation=None if hold else row.get('explanation'),
                  answer_status='on_hold' if hold else 'unreviewed_source',hold_reason=hold,
                  source_name=Path(row.get('source_path','')).name,snapshot_id=summary['snapshot_id'])
    figures = []
    original = metadata.get('original_image')
    if original:
        figures.append({'kind':'original','key':original.get('sha256'),'field':'prompt'})
    for kind, key, collection in [('diagram','code_sha256','rendered_diagrams'),('source','sha256','source_images')]:
        for binding in metadata.get(collection,[]):
            figures.append({'kind':kind,'key':binding.get(key),'field':binding.get('field','prompt')})
    if version == grammar.VERSION:
        result.update(answer_status='family_ai_reviewed', suggested_grades=metadata['suggested_grades'],
                      knowledge_point_ids=metadata['knowledge_point_ids'])
    result['figures'] = [f for f in figures if isinstance(f['key'],str) and re.fullmatch(r'[a-f0-9]{64}',f['key']) and (not hold or f['field']!='explanation')]
    # Authored IM adaptations are learning explanations, not formal assessments.
    adaptation = metadata.get('checked_lesson_adaptation') or metadata.get('checked_teaching_adaptation')
    if adaptation and adaptation.get('candidate_item_id'):
        item = conn.execute("SELECT prompt,expected_answer,explanation,status,content_scope FROM assessment_items WHERE id=? AND course_version_id=?", (adaptation['candidate_item_id'],version)).fetchone()
        if item and item['status']!='retired' and item['content_scope']=='BUNDLED':
            result['worked_example'] = {'prompt':item['prompt'],'answer':item['expected_answer'],'explanation':item['explanation'],'status':item['status']}
    return result


def figure(conn, stock_root, *, version, identity, kind, key, allowed):
    row, folder, _ = _record(conn,stock_root,version,identity,allowed)
    reviewed = family_reviewed.figure(stock_root,row,kind,key)
    if reviewed is not None:return reviewed
    return figure_data(row,folder,identity=identity,kind=kind,key=key)


def figure_data(row,folder,*,identity,kind,key,resource_root=None,legacy_fallback=True,image_field=None):
    if not re.fullmatch(r'[a-f0-9]{64}',key):
        raise HTTPException(400,'Invalid image identity')
    metadata = row.get('metadata',{})
    if kind=='original':
        bindings_ = [metadata.get('original_image') or {}]; field='sha256'; directory='scienceqa-original-images'
    elif kind=='diagram':
        bindings_=metadata.get('rendered_diagrams',[]); field='code_sha256'; directory='math-rendered-images'
    elif kind=='source':
        bindings_=metadata.get('source_images',[]); field='sha256'; directory='historical-original-images'
    else:
        raise HTTPException(404,'Image type not found')
    matches = [b for b in bindings_ if b.get(field)==key]
    if not matches:
        raise HTTPException(404,'Image is not attached to this material')
    binding = matches[0]
    if any(any(b.get(k)!=binding.get(k) for k in ('sha256','bytes','record_id','source_sha256','raw_sha256')) for b in matches):
        raise HTTPException(503,'Conflicting image bindings')
    if image_field is not None:matches=[b for b in matches if b.get('field','prompt')==image_field]
    if not matches:raise HTTPException(404,'Image is not attached to this material field')
    binding=next((b for b in matches if b.get('field','prompt')!='explanation'),matches[0])
    digest=binding.get('sha256','')
    if binding.get('field')=='explanation' and (_hold(metadata) or row.get('state')=='needs_fact_check'):
        raise HTTPException(409,'The source solution is on hold')
    if not re.fullmatch(r'[a-f0-9]{64}',digest) or any(binding.get(k)!=row.get(k) for k in ('source_sha256','raw_sha256')) or binding.get('record_id')!=identity:
        raise HTTPException(503,'Image source binding is invalid')
    from .content_resources import read_png
    root=resource_root if resource_root is not None else folder.parent.parent
    return read_png(root,digest,binding.get('bytes'),
                    legacy_path=folder/directory/(digest+'.png') if legacy_fallback else None,
                    legacy_root=folder if legacy_fallback else None)



def document(conn, kb_root, *, version, library, name, allowed):
    _authorized_source(conn,version,library,'',allowed)
    # Only this authored collection lacks a typed stock reader. Other source
    # files can mix subjects and must remain behind the typed course boundary.
    if library!='math-content-review' or Path(name).name!=name or name not in {d['id'] for d in _documents(kb_root,library)}:
        raise HTTPException(404,'Learning document not found')
    path=_library_dir(kb_root,library)/'raw'/name
    if path.stat().st_size>2*1024*1024:
        raise HTTPException(413,'Learning document exceeds the reading limit')
    try:
        content=path.read_text()
    except (OSError,UnicodeError):
        raise HTTPException(503,'Learning document cannot be read') from None
    return {'title':path.stem,'content':content,'review_status':'reference_pending_review','sha256':hashlib.sha256(content.encode()).hexdigest()}
