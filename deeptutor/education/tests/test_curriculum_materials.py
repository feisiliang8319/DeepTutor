"""Publication, current-snapshot readback and real data/role boundary tests."""
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from deeptutor.education.api.app import create_app
from deeptutor.education.api.account_identity import AccountIdentity
from deeptutor.education.application import curriculum_catalog as catalog
from deeptutor.education.storage.sqlite import open_database, check_trigger_integrity
from deeptutor.education.tests.test_web_loop import web_db

SCIENCE='cv-science-inquiry-1.0.0'
LANGUAGE='cv-language-skills-1.0.0'
MATH='cv-math-advanced-1.0.0'
GRADE4='cv-ccss-g4-1.0.0'


def source_row(name,library,subject='',**extra):
    return {'id':hashlib.sha256(name.encode()).hexdigest(),'library':library,'title':name,
            'prompt':name+' source question','options':[],'answer':'reference answer',
            'explanation':'reference reasoning','lecture':'background','kind':'question',
            'metadata':{'subject':subject,'topic':'topic','type':'Algebra'},
            'source_grade':'grade4','source_difficulty':'Level 2','state':'needs_curriculum_review',
            'approval':'unreviewed','source_path':library+'/raw/source.md','rights':'source_claim_only',
            'issues':[],'source_sha256':'a'*64,'raw_sha256':'b'*64,**extra}


@pytest.fixture
def materials(web_db):
    base=web_db.parent;kb=base/'knowledge_bases';stock=base/'content-stock'
    sid='1'*64;folder=stock/'snapshots'/sid;folder.mkdir(parents=True)
    sources=[source_row('natural','scienceqa','natural science'),source_row('language','scienceqa','language science'),
             source_row('math','math-competition'),source_row('lesson','im-g4-full',kind='lesson',metadata={'lesson_brief':{'unit':1}})]
    for library in ['scienceqa','math-competition','im-g4-full','math-content-review']:
        path=kb/library;path.mkdir(parents=True);(path/'metadata.json').write_text('{"last_updated":"2026-09-30"}')
    raw=kb/'math-content-review/raw';raw.mkdir();(raw/'numbers.md').write_text('# Numbers\nA source-bound worked example.')
    summary={'snapshot_id':sid,'created_at':'2026-09-30T00:00:00Z','libraries':[{'library':s} for s in ['scienceqa','math-competition','im-g4-full']]}
    (folder/'summary.json').write_text(json.dumps(summary));(stock/'current.json').write_text(json.dumps({'snapshot_id':sid}))
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        db.execute('CREATE TABLE records(id TEXT PRIMARY KEY,library TEXT,data_json TEXT)')
        db.executemany('INSERT INTO records VALUES(?,?,?)',[(r['id'],r['library'],json.dumps(r)) for r in sources])
    conn=open_database(web_db);catalog.publish(conn,kb,actor='synthetic-admin');conn.close()
    return SimpleNamespace(db=web_db,kb=kb,stock=stock,folder=folder,rows=sources)


def protected_state(conn):
    return {name:[tuple(r) for r in conn.execute(f'SELECT * FROM {name}')] for name in
            ['assessment_items','content_reviews','student_attempts','judgment_records','enrollments','subject_placements','assessment_courses','assessment_item_tags']}


def test_publish_is_idempotent_and_preserves_academic_evidence(materials):
    with open_database(materials.db) as conn:
        before=protected_state(conn)
        courses=[tuple(r) for r in conn.execute('SELECT * FROM course_versions')]
        curriculum=[tuple(r) for r in conn.execute('SELECT * FROM course_curricula')]
        catalog.publish(conn,materials.kb,actor='second-publisher')
        assert before==protected_state(conn)
        assert courses==[tuple(r) for r in conn.execute('SELECT * FROM course_versions')]
        assert curriculum==[tuple(r) for r in conn.execute('SELECT * FROM course_curricula')]
        assert not check_trigger_integrity(conn)


def test_all_sources_reach_the_catalog_without_grade_inference(materials):
    with open_database(materials.db) as conn:
        result=catalog.catalog(conn,materials.stock,materials.kb,None)
        by_id={c['course_version_id']:c for c in result['courses']}
        assert result['material_count']==5  # Four source records plus one authored document.
        assert by_id[SCIENCE]['material_count']==1 and by_id[LANGUAGE]['material_count']==1
        assert by_id[GRADE4]['material_count']==2
        assert by_id[MATH]['level']=='Advanced'
        assert all(c['assessment_published']==0 for c in result['courses'] if c['course_version_id']!='cv-web-1')


def test_new_snapshot_updates_reads_without_republishing_or_restarting(materials):
    with open_database(materials.db) as conn:
        first=catalog.catalog(conn,materials.stock,materials.kb,None)
        before=protected_state(conn)
        newer=materials.stock/'snapshots'/('2'*64);newer.mkdir()
        shutil.copy2(materials.folder/'catalog.sqlite3',newer/'catalog.sqlite3')
        report=json.loads((materials.folder/'summary.json').read_text());report['snapshot_id']='2'*64
        (newer/'summary.json').write_text(json.dumps(report))
        changed={**materials.rows[0],'explanation':'corrected explanation'}
        extra=source_row('newly published','scienceqa','natural science')
        with sqlite3.connect(newer/'catalog.sqlite3') as db:
            db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(changed),changed['id']))
            db.execute('INSERT INTO records VALUES(?,?,?)',(extra['id'],extra['library'],json.dumps(extra)))
        (materials.stock/'current.json').write_text(json.dumps({'snapshot_id':'2'*64}))
        second=catalog.catalog(conn,materials.stock,materials.kb,None)
        assert second['material_count']==first['material_count']+1 and second['snapshot_id']=='2'*64
        detail=catalog.record(conn,materials.stock,version=SCIENCE,identity=changed['id'],allowed={'scienceqa'})
        assert detail['explanation']=='corrected explanation'
        assert protected_state(conn)==before


def test_course_subject_filter_and_revoked_library_cannot_be_bypassed(materials):
    with open_database(materials.db) as conn:
        result=catalog.records(conn,materials.stock,version=SCIENCE,library='scienceqa',subject_filter='natural science',allowed={'scienceqa'})
        assert [r['id'] for r in result['items']]==[materials.rows[0]['id']]
        for options in [dict(version=SCIENCE,identity=materials.rows[1]['id'],allowed={'scienceqa'}),
                        dict(version=SCIENCE,identity=materials.rows[0]['id'],allowed=set()),
                        dict(version=MATH,identity=materials.rows[0]['id'],allowed={'scienceqa','math-competition'})]:
            with pytest.raises(HTTPException) as error:catalog.record(conn,materials.stock,**options)
            assert error.value.status_code==403
        with pytest.raises(HTTPException):
            catalog.records(conn,materials.stock,version=SCIENCE,library='scienceqa',subject_filter='',allowed={'scienceqa'})


def test_filter_quotes_and_wildcards_are_literal(materials):
    with open_database(materials.db) as conn:
        result=catalog.records(conn,materials.stock,version=SCIENCE,library='scienceqa',subject_filter='natural science',allowed={'scienceqa'},q="%' OR 1=1 --")
        assert result['total']==0
        with pytest.raises(HTTPException):
            catalog.records(conn,materials.stock,version=SCIENCE,library='scienceqa',subject_filter='natural science',allowed={'scienceqa'},page=-1)


def test_held_answer_and_solution_image_stay_unavailable(materials):
    row=materials.rows[0]
    row['metadata']['missing_explanation_review']={'source_issue_review':{'status':'answer_on_hold','reason_en':'Required diagram is absent'}}
    row['metadata']['rendered_diagrams']=[{'code_sha256':'e'*64,'sha256':'d'*64,'field':'explanation'}]
    with sqlite3.connect(materials.folder/'catalog.sqlite3') as db:
        db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(row),row['id']))
    with open_database(materials.db) as conn:
        detail=catalog.record(conn,materials.stock,version=SCIENCE,identity=row['id'],allowed={'scienceqa'})
        assert detail['answer'] is None and detail['explanation'] is None
        assert detail['answer_status']=='on_hold' and detail['figures']==[]
        assert 'reference answer' not in json.dumps(detail)
        with pytest.raises(HTTPException) as error:
            catalog.figure(conn,materials.stock,version=SCIENCE,identity=row['id'],kind='diagram',key='e'*64,allowed={'scienceqa'})
        assert error.value.status_code==409


def test_source_bound_image_hash_and_permissions(materials):
    row=materials.rows[0];blob=b'\x89PNG\r\n\x1a\nsynthetic-image';digest=hashlib.sha256(blob).hexdigest()
    row['metadata']['original_image']={'sha256':digest,'bytes':len(blob),'record_id':row['id'],'source_sha256':row['source_sha256'],'raw_sha256':row['raw_sha256']}
    images=materials.folder/'scienceqa-original-images';images.mkdir();path=images/(digest+'.png');path.write_bytes(blob)
    with sqlite3.connect(materials.folder/'catalog.sqlite3') as db:db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(row),row['id']))
    with open_database(materials.db) as conn:
        kwargs=dict(version=SCIENCE,identity=row['id'],kind='original',key=digest)
        assert catalog.figure(conn,materials.stock,allowed={'scienceqa'},**kwargs)==blob
        with pytest.raises(HTTPException) as e:catalog.figure(conn,materials.stock,allowed=set(),**kwargs)
        assert e.value.status_code==403
        path.write_bytes(blob[:-1]+b'x')
        with pytest.raises(HTTPException) as e:catalog.figure(conn,materials.stock,allowed={'scienceqa'},**kwargs)
        assert e.value.status_code==503


def test_document_access_never_escapes_library_or_mixed_subject_filter(materials):
    with open_database(materials.db) as conn:
        assert '# Numbers' in catalog.document(conn,materials.kb,version=GRADE4,library='math-content-review',name='numbers.md',allowed={'math-content-review'})['content']
        for library,name in [('math-content-review','../metadata.json'),('im-g4-full','source.md')]:
            with pytest.raises(HTTPException):catalog.document(conn,materials.kb,version=GRADE4,library=library,name=name,allowed=None)
        with pytest.raises(HTTPException) as error:
            catalog.document(conn,materials.kb,version=GRADE4,library='math-content-review',name='numbers.md',allowed=set())
        assert error.value.status_code==403


def test_authenticated_http_routes_keep_admin_and_family_boundaries(materials,monkeypatch):
    from deeptutor.education.api import curriculum
    from deeptutor.multi_user import teaching_grants,teaching_identity
    monkeypatch.setattr(curriculum,'knowledge_root',lambda:materials.kb)
    monkeypatch.setattr(teaching_identity,'active',lambda:False)
    grants={'parent':['admin:kb:scienceqa'],'student':['admin:kb:scienceqa']}
    monkeypatch.setattr(teaching_grants,'effective',lambda user:SimpleNamespace(knowledge_bases=grants[user]))
    class Access:
        def authenticate(self,request):
            role=request.headers.get('authorization','').removeprefix('Bearer ')
            if role not in {'admin','parent','student'}:raise HTTPException(401,'Sign in required')
            return AccountIdentity(role,role,role)
    client=TestClient(create_app(materials.db,account_access=Access()))
    path=f'/api/edu/curriculum/courses/{SCIENCE}/records/{materials.rows[0]["id"]}'
    assert client.get(path).status_code==401
    for role in ['admin','parent','student']:
        response=client.get(path,headers={'Authorization':'Bearer '+role})
        assert response.status_code==200 and response.headers['cache-control']=='private, no-store'
    assert client.post('/api/edu/curriculum/sync',headers={'Authorization':'Bearer parent'}).status_code==403
    assert client.post('/api/edu/curriculum/sync',headers={'Authorization':'Bearer admin','origin':'https://evil.invalid'}).status_code==403
    grants['student']=[]
    assert client.get(path,headers={'Authorization':'Bearer student'}).status_code==403
    assert client.get(path,headers={'Cf-Access-Authenticated-User-Email':'admin@example.invalid'}).status_code==401


def test_missing_snapshot_is_visible_failure_not_empty_success(materials):
    (materials.stock/'current.json').write_text('{"snapshot_id":"missing"}')
    with open_database(materials.db) as conn:
        with pytest.raises(HTTPException) as error:catalog.catalog(conn,materials.stock,materials.kb,None)
        assert error.value.status_code==503
