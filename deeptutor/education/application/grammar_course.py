"""English Grammar's independently reviewed, immutable family resource pack.

The scienceqa entitlement is inherited, but its mixed source catalog is never
used as Grammar content. Source approvals and formal assessments are separate.
"""
from collections import Counter
from pathlib import Path
import hashlib
import json
import re

from fastapi import HTTPException

VERSION = 'cv-english-grammar-1.0.0'
LIBRARY = 'scienceqa'
SUBJECT = 'english grammar'
COURSE = ('course-english-grammar', VERSION, 'English Grammar', 'english_grammar',
          'Multi-grade', 'english-grammar',
          'Independent grammar knowledge points across three school stages; reviewed family exercises and explicitly marked material gaps',
          ((LIBRARY, SUBJECT),))


def load(stock_root):
    root = Path(stock_root) / 'resources' / 'courses' / 'english-grammar'
    try:
        pointer = root / 'current.json'
        if root.is_symlink() or pointer.is_symlink():
            raise ValueError('Unsafe resource path')
        digest = json.loads(pointer.read_text())['sha256']
        if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
            raise ValueError('Invalid resource identity')
        path = root / (digest + '.json')
        if path.is_symlink() or not path.resolve().is_relative_to(Path(stock_root).resolve()):
            raise ValueError('Unsafe resource path')
        if path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError('Resource too large')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError('Resource changed')
        pack = json.loads(raw)
        if pack['course_version_id'] != VERSION or pack['schema_version'] != 1:
            raise ValueError('Invalid resource version')
        records = pack['records']
        ids = [r['id'] for r in records]
        if len(set(ids)) != len(ids):
            raise ValueError('Duplicate record identity')
        for row in records:
            if (not re.fullmatch(r'[a-f0-9]{64}', row['id']) or
                row['library'] != LIBRARY or row['metadata']['subject'] != SUBJECT or
                row['approval'] != 'family_ai_reviewed' or row['kind'] != 'question' or
                not row['metadata']['grammar_stages'] or
                set(row['metadata']['grammar_stages']) - {'elementary', 'middle', 'high'} or
                not row['prompt'] or not row['explanation'] or not row['answer'] or
                (row['options'] and row['answer'] not in row['options']) or
                (not row['options'] and row['metadata']['practice_mode'] != 'discussion_only')):
                raise ValueError('Invalid reviewed record')
        return pack, root / digest, {'snapshot_id': digest, 'created_at': pack['created_at']}
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'English Grammar resources require operator verification') from None


def find(stock_root, identity):
    pack, folder, summary = load(stock_root)
    row = next((r for r in pack['records'] if r['id'] == identity), None)
    if row is None:
        raise HTTPException(404, 'Grammar material not found')
    return row, folder, summary


def outline(stock_root):
    pack, _, _ = load(stock_root)
    counts = Counter(r['metadata']['topic'] for r in pack['records'])
    return {'record_count': len(pack['records']),
            'units': [{'title': title, 'records': count} for title, count in sorted(counts.items())],
            'grades': []}


def records(stock_root, *, page, q, unit, grade, stage):
    pack, _, summary = load(stock_root)
    values = [r for r in pack['records']
              if (not stage or stage in r['metadata']['grammar_stages'])
              and (not unit or r['metadata']['topic'] == unit)
              and (not grade or grade in r['metadata']['suggested_grades'])
              and (not q.strip() or q.strip().casefold() in (r['title']+' '+r['prompt']).casefold())]
    fields = ('id', 'title', 'kind', 'source_grade', 'source_difficulty', 'state', 'approval')
    return {'items': [{**{k: r.get(k) for k in fields}, 'preview': r['prompt'][:300]}
                      for r in values[page*20:page*20+20]],
            'total': len(values), 'page': page, 'snapshot_id': summary['snapshot_id']}


def chat_context(stock_root, stage, unit=''):
    pack, _, summary = load(stock_root)
    selected = [r for r in pack['records'] if stage in r['metadata']['grammar_stages']
                and (not unit or r['metadata']['topic'] == unit)]
    return {'resource_sha256': summary['snapshot_id'], 'coverage_complete': False,
            'knowledge_points': [{k: n[k] for k in ('id','title','group_title','coverage_status','material_count')}
                                 for n in pack['knowledge_points'] if n['stage'] == stage],
            'reviewed_examples': [{k: r[k] for k in ('id','prompt','options','answer','explanation')}
                                  for r in selected[:3]],
            'scope': 'Family AI-reviewed derivatives only. Missing materials remain preparation targets. '
                     'The original mixed ScienceQA library is not a Grammar teaching collection.'}


def activate(conn, stock_root, kb_root, *, actor):
    """Add only Grammar's registry/knowledge rows, never grants or assessments."""
    from . import course_taxonomy
    from deeptutor.education.storage.sqlite import transaction
    pack, _, summary = load(stock_root)
    if not (Path(kb_root)/LIBRARY/'metadata.json').is_file():
        raise HTTPException(503, 'Grammar source entitlement is unavailable')
    cid, vid, title, subject, level, key, note, _ = COURSE
    points = pack['knowledge_points']
    ids = {n['id'] for n in points}
    if len(ids) != len(points) or any(p not in ids for n in points for p in n['prerequisites']):
        raise HTTPException(503, 'Grammar knowledge graph is invalid')
    stamp = pack['created_at']
    def exact_insert(table, columns, values, key_column, key_value):
        current = conn.execute('SELECT '+','.join(columns)+' FROM '+table+' WHERE '+key_column+'=?',(key_value,)).fetchone()
        if current:
            if tuple(current) != tuple(values):
                raise HTTPException(409, 'Existing Grammar registry conflicts with this release: '+table)
        else:
            conn.execute('INSERT INTO '+table+'('+','.join(columns)+') VALUES('+','.join('?' for _ in values)+')',values)
    with transaction(conn):
        exact_insert('courses',['id','subject_key','title','created_at','level'],[cid,subject,title,stamp,level],'id',cid)
        exact_insert('course_versions',['id','course_id','version','content_hash','status','created_at'],
                     [vid,cid,'1.0.0',summary['snapshot_id'],'active',stamp],'id',vid)
        exact_insert('course_curricula',['course_version_id','curriculum_key','scope_note','published_at','published_by'],
                     [vid,key,note,stamp,actor],'course_version_id',vid)
        current = [tuple(r) for r in conn.execute('SELECT library,subject_filter FROM course_material_sources WHERE course_version_id=?',(vid,))]
        if current and current != [(LIBRARY,SUBJECT)]:
            raise HTTPException(409, 'Unexpected Grammar source binding')
        conn.execute('INSERT INTO course_material_sources VALUES(?,?,?) ON CONFLICT DO NOTHING',(vid,LIBRARY,SUBJECT))
        category,discipline,stages,policy=course_taxonomy.CLASSIFICATIONS[VERSION]
        exact_insert('course_classifications',['course_version_id','category','discipline','stages_json','language_policy'],
                     [vid,category,discipline,json.dumps(stages),policy],'course_version_id',vid)
        for order,n in enumerate(points):
            exact_insert('knowledge_nodes',['id','course_version_id','code','node_type','title','sort_order','standard_code'],
                         [n['id'],vid,n['code'],'grammar_skill',n['title'],order,None],'id',n['id'])
        for n in points:
            for prerequisite in n['prerequisites']:
                conn.execute('INSERT INTO knowledge_edges VALUES(?,?,?,?) ON CONFLICT DO NOTHING',(vid,prerequisite,n['id'],'PREREQUISITE'))
    return {'course_version_id':vid,'resource_sha256':summary['snapshot_id'],'knowledge_points':len(points),'materials':len(pack['records'])}
