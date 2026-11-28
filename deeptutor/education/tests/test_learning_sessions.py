import json
import sqlite3
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from deeptutor.education.application import learning_sessions as engine
from deeptutor.education.api import learning_sessions as api
from deeptutor.education.api.app import create_app
from deeptutor.education.api.account_identity import AccountIdentity
from deeptutor.education.storage.sqlite import open_database
from deeptutor.education.tests.test_curriculum_materials import materials,source_row,SCIENCE,protected_state
from deeptutor.education.tests.test_web_loop import web_db,LEARNER


@pytest.fixture
def ready(materials):
    engine.source_pool.cache_clear()
    with sqlite3.connect(materials.folder/'catalog.sqlite3') as db:
        for n in range(24):
            row=source_row('practice-'+str(n),'scienceqa','natural science',options=['Alpha','Beta'],answer='Beta',explanation='SOURCE_SECRET_REASON',lecture='A concept hint')
            db.execute('INSERT INTO records VALUES(?,?,?)',(row['id'],row['library'],json.dumps(row)))
    return materials


def selected():
    return dict(course_version_id=SCIENCE,library='scienceqa',subject='natural science',unit='',grade='',difficulty='')


def issue(conn,r,purpose='practice'):
    return engine.create(conn,r.stock,{'scienceqa'},LEARNER,selected(),purpose,'checkin')


def test_selection_scope_and_stale_revision(ready):
    with open_database(ready.db) as c:
        value=engine.validate_selection(c,ready.stock,{'scienceqa'},selected())
        engine.save_selection(c,'student',value,0)
        assert engine.selection(c,'other')['selection'] is None
        with pytest.raises(HTTPException):engine.save_selection(c,'student',value,0)
        with pytest.raises(HTTPException):engine.validate_selection(c,ready.stock,set(),selected())
        with pytest.raises(HTTPException):engine.validate_selection(c,ready.stock,{'scienceqa'},{**selected(),'unit':'not a real topic'})


def test_practice_is_durable_whole_set_and_not_academic_evidence(ready):
    with open_database(ready.db) as c:
        before=protected_state(c);paper=issue(c,ready);row=engine.owned(c,paper['id'],LEARNER)
        assert len(paper['items'])==5 and 'SOURCE_SECRET_REASON' not in json.dumps(paper)
        assert all('answer' not in q and 'lecture' not in q for q in paper['items'])
        answers={q['id']:'B' for q in paper['items']}
        assert engine.draft(c,row,answers,0)=={'revision':1}
        assert engine.public_session(c,row)['draft']==answers
        with pytest.raises(HTTPException):engine.submit(c,ready.stock,row,{next(iter(answers)):'B'})
        result=engine.submit(c,ready.stock,row,answers)
        assert result['outcome']=='submitted' and len(result['results'])==5
        assert result['course_title']
        assert all(r['choices']==[{'label':'A','text':'Alpha'},{'label':'B','text':'Beta'}] for r in result['results'] if r['item_id'].startswith('practice-'))
        # Retry cannot rewrite original answers, even with different content.
        again=engine.submit(c,ready.stock,row,{k:'A' for k in answers})
        assert again['answers']==answers
        assert protected_state(c)==before
        with pytest.raises(sqlite3.IntegrityError):c.execute("UPDATE learning_session_results SET answers_json='{}'")


def test_quiz_never_gives_hints_and_deadline_uses_saved_answers(ready,monkeypatch):
    with open_database(ready.db) as c:
        paper=issue(c,ready,'quiz');row=engine.owned(c,paper['id'],LEARNER)
        with pytest.raises(HTTPException) as e:engine.hint(c,ready.stock,row,paper['items'][0]['id'])
        assert e.value.status_code==403
        answers={q['id']:'A' for q in paper['items']};engine.draft(c,row,answers,0)
        monkeypatch.setattr(engine.time,'time',lambda:paper['deadline']+1)
        result=engine.submit(c,ready.stock,row,{k:'B' for k in answers})
        assert result['answers']==answers


def test_practice_hint_and_draft_conflict(ready):
    with open_database(ready.db) as c:
        paper=issue(c,ready);row=engine.owned(c,paper['id'],LEARNER)
        hint=engine.hint(c,ready.stock,row,paper['items'][0]['id']);assert 'hint' in hint and 'SOURCE_SECRET_REASON' not in json.dumps(hint)
        engine.draft(c,row,{},0)
        with pytest.raises(HTTPException) as e:engine.draft(c,row,{},0)
        assert e.value.status_code==409
        with pytest.raises(HTTPException):engine.owned(c,paper['id'],'another-learner')


def test_held_duplicate_and_incomplete_sources_excluded(ready):
    for extra in ({'state':'needs_fact_check'},{'duplicate_of':'x'},{'issues':['missing_figure']},{'metadata':{'review':{'status':'answer_on_hold'}}},{'answer':''},{'explanation':''}):
        assert not engine.eligible(source_row('bad','scienceqa',**extra))


def test_new_source_hold_suppresses_saved_answer(ready):
    with open_database(ready.db) as c:
        paper=issue(c,ready);row=engine.owned(c,paper['id'],LEARNER);key=paper['items'][0]['id']
        with sqlite3.connect(ready.folder/'catalog.sqlite3') as stock:
            data=json.loads(stock.execute('SELECT data_json FROM records WHERE id=?',(key,)).fetchone()[0]);data['state']='needs_fact_check'
            stock.execute('UPDATE records SET data_json=? WHERE id=?',(json.dumps(data),key))
        result=engine.submit(c,ready.stock,row,{q['id']:'B' for q in paper['items']})
        item=next(r for r in result['results'] if r['item_id']==key)
        assert item['source_withdrawn'] and item['correct_answer'] is None and item['explanation'] is None


def test_http_student_scope_quiz_guard_and_no_formal_changes(ready,monkeypatch):
    from deeptutor.multi_user import teaching_grants,teaching_identity,teaching_evidence
    monkeypatch.setattr(teaching_identity,'active',lambda:False)
    monkeypatch.setattr(api.language,'preferred_language',lambda user:'en')
    monkeypatch.setattr(teaching_grants,'effective',lambda user:SimpleNamespace(knowledge_bases=['admin:kb:scienceqa'],features=['quiz','chat']))
    class Access:
        def authenticate(self,request):
            role=request.headers.get('authorization','').removeprefix('Bearer ')
            if role not in {'student','parent','other'}:raise HTTPException(401,'Sign in')
            return AccountIdentity(role,'dtu-web' if role=='student' else role,'student' if role=='other' else role)
    client=TestClient(create_app(ready.db,account_access=Access()));headers={'Authorization':'Bearer student'}
    assert client.get('/api/edu/learning/catalog').status_code==401
    assert client.post('/api/edu/learning-sessions',json={**selected(),'purpose':'practice'},headers={'Authorization':'Bearer parent'}).status_code==403
    assert client.post('/api/edu/learning-sessions',json={**selected(),'purpose':'quiz'},headers={**headers,'Origin':'https://evil.invalid'}).status_code==403
    result=client.post('/api/edu/learning-sessions',json={**selected(),'purpose':'quiz'},headers=headers);assert result.status_code==200,result.text
    paper=result.json();prefix='/api/edu/learning-sessions/'+paper['id']
    assert client.get('/api/edu/curriculum',headers=headers).status_code==423
    assert client.put('/api/edu/learning/selection',json={**selected(),'revision':0},headers=headers).status_code==423
    assert client.get(prefix+'/hints/'+paper['items'][0]['id'],headers=headers).status_code==423
    monkeypatch.setenv('TEACHING_EDUCATION_DB',str(ready.db))
    with pytest.raises(teaching_evidence.ActiveAssessmentError):teaching_evidence.assert_no_active_assessment('dtu-web')
    answer={q['id']:'A' for q in paper['items']};response=client.post(prefix+'/submit',json={'answers':answer},headers=headers)
    assert response.status_code==200,response.text
    teaching_evidence.assert_no_active_assessment('dtu-web')
    assert client.get('/api/edu/learning/catalog',headers=headers).status_code==200


def test_chat_explicit_course_request_persists_same_context(ready,monkeypatch):
    from deeptutor.multi_user.learning_context import resolve
    monkeypatch.setenv('TEACHING_EDUCATION_DB',str(ready.db))
    value=resolve('student','开始学习自然科学',{'scienceqa'})
    assert value['course_version_id']==SCIENCE and value['knowledge_bases']==['admin:kb:scienceqa']
    with open_database(ready.db) as c:assert engine.selection(c,'student')['selection']['course_version_id']==SCIENCE
    assert resolve('student','Explain a concept',{'scienceqa'})['course_version_id']==SCIENCE
    with pytest.raises(RuntimeError):resolve('student','Explain a concept',set())


def test_source_figures_and_inferred_unit_remain_bound_to_session():
    from pathlib import Path
    data=source_row('q','qasc',metadata={'subject':'science','topic_(inferred)':'Food chains','original_image':{'sha256':'abc'},'rendered_diagrams':[{'code_sha256':'xyz','field':'explanation'}]})
    q=engine.source_question(data,Path('/snapshots/snapshot'),SCIENCE)
    assert q['unit']=='Food chains'
    links=engine.figure_links({'id':'owned-session'},q)
    assert links==[{'kind':'original','key':'abc','field':'prompt','url':f"/api/edu/learning-sessions/owned-session/images/{data['id']}/original/abc"},{'kind':'diagram','key':'xyz','field':'explanation','url':f"/api/edu/learning-sessions/owned-session/images/{data['id']}/diagram/xyz"}]
