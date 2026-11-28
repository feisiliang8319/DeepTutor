import base64
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from deeptutor.education.application import content_resources as resources, curriculum_catalog as catalog, stock_reader
from deeptutor.education.application.materialize_resources import materialize
from deeptutor.education.tests.test_curriculum_materials import source_row, materials, SCIENCE
from deeptutor.education.tests.test_learning_sessions import ready, selected, issue, engine, api, LEARNER
from deeptutor.education.tests.test_web_loop import web_db
from deeptutor.education.storage.sqlite import open_database
from deeptutor.education.api.app import create_app
from deeptutor.education.api.account_identity import AccountIdentity

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5ZkAAAAASUVORK5CYII=')
CODE = hashlib.sha256(b'original diagram code').hexdigest()
EXPLANATION_CODE = hashlib.sha256(b'explanation-only diagram code').hexdigest()


def attach(folder, row, *, kind='original', field='prompt', blob=PNG):
    digest = hashlib.sha256(blob).hexdigest()
    binding = dict(sha256=digest, bytes=len(blob), record_id=row['id'], source_sha256=row['source_sha256'],
                   raw_sha256=row['raw_sha256'], field=field, review_status='unreviewed')
    if kind == 'diagram':
        binding['code_sha256'] = CODE
        row['metadata']['rendered_diagrams'] = [binding]
        directory = 'math-rendered-images'
    elif kind == 'source':
        binding['original_image_sha256'] = digest
        row['metadata']['source_images'] = [binding]
        directory = 'historical-original-images'
    else:
        row['metadata']['original_image'] = binding
        directory = 'scienceqa-original-images'
    path = folder/directory/(digest+'.png')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return binding


@pytest.fixture
def asset(tmp_path):
    root = tmp_path/'content-stock'
    folder = root/'snapshots'/('1'*64)
    folder.mkdir(parents=True)
    row = source_row('original', 'scienceqa', rights={'license': 'do not upgrade'},
                     approval='unreviewed', metadata={'review': {'status': 'answer_on_hold'}, 'proof': {'sha256': 'c'*64}})
    source=b'Exact immutable original source; rights and hold remain pending.\n'
    row['source_sha256']=hashlib.sha256(source).hexdigest()
    row['raw_sha256']=hashlib.sha256(source).hexdigest()
    objects=folder/'objects';objects.mkdir()
    (objects/(row['source_sha256']+'.md')).write_bytes(source)
    binding = attach(folder, row)
    return root, folder, row, binding


def blob_path(root, digest):
    return root/'resources/assets/sha256'/digest[:2]/(digest+'.png')


def record_path(root, ref):
    digest = ref['record_sha256']
    return root/'resources/records/sha256'/digest[:2]/(digest+'.json')


def test_record_and_bytes_survive_snapshot_move_without_semantic_upgrade(asset):
    root, folder, row, binding = asset
    ref = resources.archive_record(root, folder, row)
    assert resources.read_record(root, ref, row['id']) == row
    assert resources.archive_record(root, folder, row) == ref
    shutil.move(folder, root/'retained-test-snapshot')
    archived = resources.read_record(root, ref, row['id'])
    assert archived['rights'] == row['rights'] and archived['approval'] == 'unreviewed'
    assert archived['metadata']['review']['status'] == 'answer_on_hold'
    assert catalog.figure_data(archived, None, identity=row['id'], kind='original', key=binding['sha256'], resource_root=root, legacy_fallback=False) == PNG


@pytest.mark.parametrize('kind', ['diagram', 'source'])
def test_kind_and_code_hash_are_not_blob_identity(asset, kind):
    root, folder, row, _ = asset
    binding = attach(folder, row, kind=kind)
    ref = resources.archive_record(root, folder, row)
    archived = resources.read_record(root, ref, row['id'])
    key = CODE if kind == 'diagram' else binding['sha256']
    assert CODE != binding['sha256']
    assert catalog.figure_data(archived, None, identity=row['id'], kind=kind, key=key, resource_root=root, legacy_fallback=False) == PNG
    with pytest.raises(HTTPException):
        catalog.figure_data(archived, None, identity=row['id'], kind=kind, key='f'*64, resource_root=root, legacy_fallback=False)


def test_shared_blob_does_not_share_record_authorization(asset):
    root, folder, row, binding = asset
    ref = resources.archive_record(root, folder, row)
    other = source_row('another', 'scienceqa')
    attach(folder, other)
    other_ref = resources.archive_record(root, folder, other)
    assert ref != other_ref
    assert len(list((root/'resources/assets').rglob('*.png'))) == 1
    with pytest.raises(HTTPException) as exc:
        resources.read_record(root, other_ref, row['id'])
    assert exc.value.status_code == 503
    with pytest.raises(HTTPException):
        catalog.figure_data(row, None, identity=other['id'], kind='original', key=binding['sha256'], resource_root=root, legacy_fallback=False)


@pytest.mark.parametrize('damage', ['blob', 'record', 'blob_symlink', 'directory_symlink', 'missing_blob', 'missing_record'])
def test_canonical_damage_never_falls_back(asset, tmp_path, damage):
    root, folder, row, binding = asset
    ref = resources.archive_record(root, folder, row)
    p = record_path(root, ref) if 'record' in damage else blob_path(root, binding['sha256'])
    if damage in {'blob', 'record'}:
        p.write_bytes(b'corrupt')
    elif damage == 'blob_symlink':
        shutil.move(p, tmp_path/'original.png')
        p.symlink_to(tmp_path/'original.png')
    elif damage == 'directory_symlink':
        directory = p.parent
        shutil.move(directory, tmp_path/'escaped')
        directory.symlink_to(tmp_path/'escaped', target_is_directory=True)
    else:
        shutil.move(p, tmp_path/'missing')
    with pytest.raises(HTTPException) as exc:
        if 'record' in damage:
            resources.read_record(root, ref, row['id'])
        else:
            catalog.figure_data(row, None, identity=row['id'], kind='original', key=binding['sha256'], resource_root=root, legacy_fallback=False)
    assert exc.value.status_code == 503
    if damage not in {'missing_blob', 'missing_record'} and 'record' not in damage:
        with pytest.raises(HTTPException) as exc:
            catalog.figure_data(row, folder, identity=row['id'], kind='original', key=binding['sha256'])
        assert exc.value.status_code == 503


def test_resources_directory_symlink_rejects_archive(asset, tmp_path):
    root, folder, row, _ = asset
    outside = tmp_path/'outside'; outside.mkdir()
    (root/'resources').symlink_to(outside, target_is_directory=True)
    with pytest.raises(HTTPException) as exc:
        resources.archive_record(root, folder, row)
    assert exc.value.status_code == 503
    assert not list(outside.iterdir())


def test_materialize_explicit_current_preserves_held_record_and_ordinary_read(asset):
    root, folder, row, binding = asset
    (root/'current.json').write_text(json.dumps({'snapshot_id': folder.name}))
    (folder/'summary.json').write_text(json.dumps({'snapshot_id': folder.name}))
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        db.execute('CREATE TABLE records(id TEXT, data_json TEXT)')
        db.execute('INSERT INTO records VALUES(?,?)', (row['id'], json.dumps(row)))
    result = materialize(root)
    assert result['records_verified'] == 1 and not result['garbage_collection']
    old = folder/'scienceqa-original-images'
    shutil.move(old, root/'preserved-originals')
    assert stock_reader.figure(root, row['id']) == PNG
    assert catalog.figure_data(row, folder, identity=row['id'], kind='original', key=binding['sha256']) == PNG
    with pytest.raises(ValueError):
        materialize(Path('content-stock'))


def test_materializer_rejects_entire_missing_source_objects_directory(asset):
    root, folder, row, _ = asset
    (root/'current.json').write_text(json.dumps({'snapshot_id': folder.name}))
    (folder/'summary.json').write_text(json.dumps({'snapshot_id': folder.name}))
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        db.execute('CREATE TABLE records(id TEXT,data_json TEXT)')
        db.execute('INSERT INTO records VALUES(?,?)',(row['id'],json.dumps(row)))
    shutil.move(folder/'objects',root/'preserved-original-source')
    with pytest.raises(ValueError,match='Required original source bytes are missing'):
        materialize(root)


def test_enumeration_never_archives_and_create_archives_only_selected(ready):
    engine.source_pool.cache_clear()
    pool = engine.source_pool(str(ready.folder), 'scienceqa', 'natural science', SCIENCE)
    assert len(pool) > 5 and not (ready.stock/'resources').exists()
    with open_database(ready.db) as conn:
        paper = issue(conn, ready)
        saved = json.loads(engine.owned(conn, paper['id'], LEARNER)['questions_json'])
        assert len(saved) == 5 and all('resource_ref' in q for q in saved)
        assert len(list((ready.stock/'resources/records').rglob('*.json'))) == 5


def test_archival_failure_creates_no_learning_row(ready):
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        for identity, raw in db.execute('SELECT id,data_json FROM records').fetchall():
            row = json.loads(raw)
            binding = attach(ready.folder, row)
            db.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(row), identity))
    (ready.folder/'scienceqa-original-images'/(binding['sha256']+'.png')).write_bytes(b'broken')
    with open_database(ready.db) as conn:
        with pytest.raises(HTTPException) as exc:
            issue(conn, ready)
        assert exc.value.status_code == 503
        assert conn.execute('SELECT COUNT(*) FROM learning_sessions').fetchone()[0] == 0


def test_cached_pool_cannot_issue_newly_held_sources(ready):
    engine.source_pool(str(ready.folder),'scienceqa','natural science',SCIENCE)
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        for identity, raw in db.execute('SELECT id,data_json FROM records').fetchall():
            row=json.loads(raw);row['metadata']['review']={'status':'answer_on_hold'}
            db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(row),identity))
    with open_database(ready.db) as conn:
        with pytest.raises(HTTPException) as exc:
            issue(conn,ready)
        assert exc.value.status_code==409
        assert conn.execute('SELECT COUNT(*) FROM learning_sessions').fetchone()[0]==0
        assert not (ready.stock/'resources').exists()


def test_materializer_preserves_exact_source_and_proof_bytes(asset):
    root, folder, row, _ = asset
    source = b'Exact original source with rights statement\n'
    package = b'{"approval":"unreviewed"}'
    proof = b'{"checked_model_only":true}'
    row['source_sha256'] = hashlib.sha256(source).hexdigest()
    row['metadata']['original_image']['source_sha256'] = row['source_sha256']
    row['metadata']['checked_teaching_adaptation'] = {
        'package_sha256': hashlib.sha256(package).hexdigest(),
        'proof_sha256': hashlib.sha256(proof).hexdigest(),
        'scope': 'model only; rights unchanged'}
    objects = folder/'objects'; objects.mkdir(exist_ok=True)
    (objects/(row['source_sha256']+'.md')).write_bytes(source)
    evidence = folder/'historical-adaptation-evidence'; evidence.mkdir()
    (evidence/'candidate.json').write_bytes(package)
    (evidence/'proof.json').write_bytes(proof)
    (root/'current.json').write_text(json.dumps({'snapshot_id': folder.name}))
    (folder/'summary.json').write_text(json.dumps({'snapshot_id': folder.name}))
    with sqlite3.connect(folder/'catalog.sqlite3') as db:
        db.execute('CREATE TABLE records(id TEXT,data_json TEXT)')
        db.execute('INSERT INTO records VALUES(?,?)', (row['id'], json.dumps(row)))
    result = materialize(root)
    manifest = json.loads(resources._read(root, 'manifests', result['manifest_sha256']))
    for path, expected in [('objects/'+row['source_sha256']+'.md', source),
                           ('historical-adaptation-evidence/candidate.json', package),
                           ('historical-adaptation-evidence/proof.json', proof)]:
        binding = next(b for b in manifest['ancillary_objects'] if b['original_path'] == path)
        assert resources._read(root, binding['kind'], binding['sha256']) == expected
    (evidence/'proof.json').write_bytes(b'changed proof')
    with pytest.raises(ValueError, match='proof bytes are missing'):
        materialize(root)


def test_legacy_session_image_remains_explicitly_supported(ready, monkeypatch):
    from fastapi import FastAPI
    from deeptutor.multi_user import teaching_grants
    monkeypatch.setattr(teaching_grants, 'effective', lambda user: SimpleNamespace(knowledge_bases=['admin:kb:scienceqa'],features=['quiz']))
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        for identity, raw in db.execute('SELECT id,data_json FROM records').fetchall():
            row=json.loads(raw);attach(ready.folder,row)
            db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(row),identity))
    with open_database(ready.db) as conn:
        paper=issue(conn,ready)
        saved=dict(engine.owned(conn,paper['id'],LEARNER))
        questions=json.loads(saved['questions_json'])
        for q in questions:q.pop('resource_ref')
        saved['id']='legacy-session';saved['questions_json']=json.dumps(questions)
        conn.execute('INSERT INTO learning_sessions VALUES(?,?,?,?,?,?,?,?)',tuple(saved[k] for k in ('id','learner_id','course_version_id','purpose','selection_json','questions_json','created_at','deadline')))
        conn.commit()
    app=FastAPI()
    @app.middleware('http')
    async def account(request,call_next):
        request.state.education_account=AccountIdentity('student','dtu-web','student')
        return await call_next(request)
    api.register(app,connect=lambda:open_database(ready.db))
    q=questions[0]; key=q['figures'][0]['key']
    result=TestClient(app).get('/api/edu/learning-sessions/legacy-session/images/'+q['id']+'/original/'+key)
    assert result.status_code==200 and result.content==PNG


def test_real_http_historical_png_and_all_session_gates(ready, monkeypatch):
    from deeptutor.multi_user import teaching_grants, teaching_identity
    monkeypatch.setattr(teaching_identity, 'active', lambda: False)
    monkeypatch.setattr(api.language, 'preferred_language', lambda user: 'en')
    monkeypatch.setattr(api.language, 'prepare_questions', lambda conn, user, questions, language: questions)
    grants = ['admin:kb:scienceqa']
    monkeypatch.setattr(teaching_grants, 'effective', lambda user: SimpleNamespace(knowledge_bases=grants, features=['quiz', 'chat']))
    class Access:
        def authenticate(self, request):
            role = request.headers.get('authorization', '').removeprefix('Bearer ')
            if role not in {'student', 'parent', 'other'}:
                raise HTTPException(401, 'Sign in')
            return AccountIdentity(role, 'dtu-web' if role == 'student' else role, 'student' if role == 'other' else role)
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        for identity, raw in db.execute('SELECT id,data_json FROM records').fetchall():
            row = json.loads(raw)
            attach(ready.folder, row)
            attach(ready.folder, row, kind='diagram', field='explanation')
            db.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(row), identity))
    from deeptutor.education.domain.learner import LearnerProfile
    from deeptutor.education.storage.repositories import LearnerRepository
    with open_database(ready.db) as conn:
        LearnerRepository(conn).create(LearnerProfile(id='other-learner',deep_tutor_user_id='other',display_name='Other',locale='en-US',created_at='2026-10-04T00:00:00Z',updated_at='2026-10-04T00:00:00Z'))
    client = TestClient(create_app(ready.db, account_access=Access()))
    headers = {'Authorization': 'Bearer student'}
    response = client.post('/api/edu/learning-sessions', json={**selected(), 'purpose': 'quiz'}, headers=headers)
    assert response.status_code == 200, response.text
    paper = response.json(); question = paper['items'][0]; prefix = '/api/edu/learning-sessions/'+paper['id']
    original = next(f['url'] for f in question['figures'] if f['kind'] == 'original')
    diagram = prefix+'/images/'+question['id']+'/diagram/'+CODE
    assert client.get(original).status_code == 401
    assert client.get(original, headers={'Authorization': 'Bearer parent'}).status_code == 403
    assert client.get(original, headers={'Authorization': 'Bearer other'}).status_code == 404
    assert client.get(original, headers=headers).content == PNG
    assert client.get(diagram, headers=headers).status_code == 403
    assert client.get(prefix+'/images/'+question['id']+'/original/'+('f'*64), headers=headers).status_code == 404
    grants.clear()
    assert client.get(original, headers=headers).status_code == 403
    grants.append('admin:kb:scienceqa')
    newer = ready.stock/'snapshots'/('2'*64); newer.mkdir()
    shutil.copy2(ready.folder/'catalog.sqlite3', newer/'catalog.sqlite3')
    report = json.loads((ready.folder/'summary.json').read_text()); report['snapshot_id'] = newer.name
    (newer/'summary.json').write_text(json.dumps(report))
    with sqlite3.connect(newer/'catalog.sqlite3') as db:
        row = json.loads(db.execute('SELECT data_json FROM records WHERE id=?', (question['id'],)).fetchone()[0])
        attach(newer, row, blob=PNG+b'new source bytes')
        db.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(row), row['id']))
    (ready.stock/'current.json').write_text(json.dumps({'snapshot_id': newer.name}))
    shutil.move(ready.folder, ready.stock/'preserved-old-snapshot')
    assert client.get(original, headers=headers).content == PNG
    with sqlite3.connect(newer/'catalog.sqlite3') as db:
        row['state'] = 'needs_fact_check'
        db.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(row), row['id']))
    assert client.get(original, headers=headers).status_code == 409
    with sqlite3.connect(newer/'catalog.sqlite3') as db:
        row['state'] = 'needs_curriculum_review'
        db.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(row), row['id']))
    response = client.post(prefix+'/submit', json={'answers': {q['id']: 'A' for q in paper['items']}}, headers=headers)
    assert response.status_code == 200, response.text
    assert client.get(diagram, headers=headers).content == PNG
    with open_database(ready.db) as conn:
        saved = json.loads(engine.owned(conn, paper['id'], LEARNER)['questions_json'])
        ref = next(q['resource_ref'] for q in saved if q['id'] == question['id'])
    record_path(ready.stock, ref).write_bytes(b'broken manifest')
    assert client.get(original, headers=headers).status_code == 503


@pytest.mark.parametrize('fields',[['prompt','prompt'],['explanation','prompt']])
def test_repeated_diagram_contexts_preserve_full_original_and_hold(asset,fields):
    root,folder,row,_=asset
    first=attach(folder,row,kind='diagram',field=fields[0]);first['ordinal']=1
    second={**first,'field':fields[1],'ordinal':2}
    row['metadata']['rendered_diagrams']=[first,second]
    ref=resources.archive_record(root,folder,row)
    archived=resources.read_record(root,ref,row['id'])
    assert archived==row
    assert len([x for x in resources.bindings(archived) if x[0]=='diagram'])==2
    assert catalog.figure_data(archived,None,identity=row['id'],kind='diagram',key=CODE,resource_root=root,legacy_fallback=False,image_field='prompt')==PNG
    if 'explanation' in fields:
        with pytest.raises(HTTPException) as exc:
            catalog.figure_data(archived,None,identity=row['id'],kind='diagram',key=CODE,resource_root=root,legacy_fallback=False,image_field='explanation')
        assert exc.value.status_code==409  # Original HOLD is retained.


@pytest.mark.parametrize('changed',['sha256','bytes','source_sha256','raw_sha256','record_id'])
def test_repeated_key_cannot_change_actual_image_or_source_binding(asset,changed):
    root,folder,row,_=asset
    first=attach(folder,row,kind='diagram',field='explanation');first['ordinal']=1
    second={**first,'field':'prompt','ordinal':2}
    second[changed]=len(PNG)+1 if changed=='bytes' else 'f'*64
    row['metadata']['rendered_diagrams']=[first,second]
    with pytest.raises(ValueError):resources.bindings(row)
    with pytest.raises(HTTPException) as exc:resources.archive_record(root,folder,row)
    assert exc.value.status_code==503


def test_shared_key_links_encode_saved_field_without_changing_single_role_urls(asset):
    _,folder,row,_=asset
    first=attach(folder,row,kind='diagram',field='explanation');first['ordinal']=1
    row['metadata']['rendered_diagrams']=[first,{**first,'field':'prompt','ordinal':2}]
    q=engine.source_question(row,folder,SCIENCE)
    links=engine.figure_links({'id':'session'},q)
    shared=[f for f in links if f['kind']=='diagram']
    assert [f['url'].split('?')[-1] for f in shared]==['field=explanation','field=prompt']
    assert '?' not in next(f['url'] for f in links if f['kind']=='original')


def test_http_explanation_first_shared_diagram_and_explanation_only_gate(ready,monkeypatch):
    from deeptutor.multi_user import teaching_grants,teaching_identity
    monkeypatch.setattr(teaching_identity,'active',lambda:False)
    monkeypatch.setattr(api.language,'preferred_language',lambda user:'en')
    monkeypatch.setattr(api.language,'prepare_questions',lambda conn,user,questions,language:questions)
    grants=['admin:kb:scienceqa']
    monkeypatch.setattr(teaching_grants,'effective',lambda user:SimpleNamespace(knowledge_bases=grants,features=['quiz','chat']))
    class Access:
        def authenticate(self,request):
            role=request.headers.get('authorization','').removeprefix('Bearer ')
            if role not in {'student','parent'}:raise HTTPException(401,'Sign in')
            return AccountIdentity(role,'dtu-web' if role=='student' else role,role)
    secret=PNG+b'EXPLANATION_ONLY_PRIVATE_BYTES'
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        for identity,raw in db.execute('SELECT id,data_json FROM records').fetchall():
            row=json.loads(raw)
            first=attach(ready.folder,row,kind='diagram',field='explanation');first['ordinal']=1
            prompt={**first,'field':'prompt','ordinal':2}
            only={**first,'code_sha256':EXPLANATION_CODE,'sha256':hashlib.sha256(secret).hexdigest(),'bytes':len(secret),'ordinal':3}
            (ready.folder/'math-rendered-images'/(only['sha256']+'.png')).write_bytes(secret)
            row['metadata']['rendered_diagrams']=[first,prompt,only]
            db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(row),identity))
    client=TestClient(create_app(ready.db,account_access=Access()));headers={'Authorization':'Bearer student'}
    response=client.post('/api/edu/learning-sessions',json={**selected(),'purpose':'quiz'},headers=headers)
    assert response.status_code==200,response.text
    paper=response.json();q=paper['items'][0];prefix='/api/edu/learning-sessions/'+paper['id']
    shared=prefix+'/images/'+q['id']+'/diagram/'+CODE
    only=prefix+'/images/'+q['id']+'/diagram/'+EXPLANATION_CODE
    assert all(f['field']!='explanation' for f in q['figures'])
    assert next(f['url'] for f in q['figures'] if f['key']==CODE)==shared+'?field=prompt'
    assert client.get(shared+'?field=prompt',headers=headers).content==PNG
    assert client.get(shared,headers=headers).content==PNG  # Legacy URL, explanation first.
    assert client.get(shared+'?field=explanation',headers=headers).status_code==403
    assert client.get(only,headers=headers).status_code==403
    assert client.get(only+'?field=prompt',headers=headers).status_code==404
    assert client.get(only+'?field=explanation',headers=headers).status_code==403
    assert client.get(shared+'?field=prompt').status_code==401
    assert client.get(shared+'?field=prompt',headers={'Authorization':'Bearer parent'}).status_code==403
    grants.clear()
    assert client.get(shared+'?field=prompt',headers=headers).status_code==403
    grants.append('admin:kb:scienceqa')
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        live=json.loads(db.execute('SELECT data_json FROM records WHERE id=?',(q['id'],)).fetchone()[0]);live['state']='needs_fact_check'
        db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(live),q['id']))
    assert client.get(shared+'?field=prompt',headers=headers).status_code==409
    with sqlite3.connect(ready.folder/'catalog.sqlite3') as db:
        live['state']='needs_curriculum_review';db.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(live),q['id']))
    response=client.post(prefix+'/submit',json={'answers':{item['id']:'A' for item in paper['items']}},headers=headers)
    assert response.status_code==200,response.text
    assert client.get(shared+'?field=explanation',headers=headers).content==PNG
    assert client.get(only+'?field=explanation',headers=headers).content==secret
