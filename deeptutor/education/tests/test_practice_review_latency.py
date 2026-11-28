"""Submission must survive slow or unavailable review translation."""
import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from deeptutor.education.api import learning_sessions as api
from deeptutor.education.api.account_identity import AccountIdentity
from deeptutor.education.api.app import create_app
from deeptutor.education.application import content_language as language
from deeptutor.education.storage.sqlite import open_database
from deeptutor.education.tests.test_learning_sessions import ready, materials, web_db, selected


def poll_review(activity):
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        response=activity.client.post(activity.prefix+'/review',headers=activity.headers)
        assert response.status_code==200,response.text
        value=response.json()
        if value.get('review_translation_failed')or not value['review_translation_pending']:
            return value
        time.sleep(.01)
    pytest.fail('Review background work did not reach an observable terminal result')


@pytest.fixture
def activity(ready, monkeypatch):
    from deeptutor.multi_user import teaching_grants, teaching_identity
    monkeypatch.setattr(teaching_identity, 'active', lambda: False)
    monkeypatch.setattr(api.language, 'preferred_language', lambda user: 'en')
    monkeypatch.setattr(teaching_grants, 'effective', lambda user: SimpleNamespace(
        knowledge_bases=['admin:kb:scienceqa'], features=['quiz', 'chat']))
    class Access:
        def authenticate(self, request):
            actor = request.headers.get('authorization', '').removeprefix('Bearer ')
            if actor not in {'student', 'other', 'parent'}:
                raise HTTPException(401, 'Sign in')
            return AccountIdentity(actor, 'dtu-web' if actor == 'student' else actor,
                                   'parent' if actor == 'parent' else 'student')
    client = TestClient(create_app(ready.db, account_access=Access()))
    headers = {'Authorization': 'Bearer student'}
    # Public questions need no translation; submitted explanations do.
    with open_database(ready.db) as c:
        import sqlite3
        with sqlite3.connect(ready.folder / 'catalog.sqlite3') as stock:
            for rid, raw in stock.execute('SELECT id,data_json FROM records').fetchall():
                q = json.loads(raw)
                q['options'] = ['Alpha', 'Beta']
                q['answer'] = 'Beta'
                q['explanation'] = '选择 Beta。'
                q['lecture'] = '观察所给选项。'
                stock.execute('UPDATE records SET data_json=? WHERE id=?', (json.dumps(q), rid))
    api.engine.source_pool.cache_clear()
    paper = client.post('/api/edu/learning-sessions', headers=headers,
                        json={**selected(), 'purpose': 'practice'}).json()
    prefix = '/api/edu/learning-sessions/' + paper['id']
    answers = {q['id']: 'B' for q in paper['items']}
    return SimpleNamespace(client=client, headers=headers, paper=paper, prefix=prefix,
                           answers=answers, db=ready.db)


def test_submit_and_read_do_not_wait_for_model_and_retry_keeps_original_answers(activity, monkeypatch):
    calls = []
    async def unavailable(*args):
        calls.append(args)
        raise TimeoutError('Synthetic slow provider')
    monkeypatch.setattr(language, 'model_translate', unavailable)
    r = activity.client.post(activity.prefix + '/submit', headers=activity.headers,
                             json={'answers': activity.answers})
    assert r.status_code == 200
    assert calls == [], 'Submission must acknowledge the saved answers without calling the model'
    data = r.json()
    assert data['outcome'] == 'submitted' and data['review_translation_pending']
    assert len(data['results']) == 5
    assert all(x['explanation'] is None and x['lecture'] is None for x in data['results'])
    read = activity.client.get(activity.prefix, headers=activity.headers)
    assert read.status_code == 200 and calls == []
    again = activity.client.post(activity.prefix + '/submit', headers=activity.headers,
                                json={'answers': {k: 'A' for k in activity.answers}})
    assert again.json()['answers'] == activity.answers and calls == []
    with open_database(activity.db) as c:
        assert c.execute('SELECT count(*) FROM learning_session_results WHERE session_id=?',
                         (activity.paper['id'],)).fetchone()[0] == 1


def test_review_step_translates_source_only_and_reuses_cache(activity, monkeypatch):
    calls = []
    async def translated(user, payload, lang):
        calls.append(payload)
        assert lang == 'en'
        assert len(payload) == 1
        assert 'your_response' not in json.dumps(payload)
        assert 'dtu-web' not in json.dumps(payload)
        return {k: {'correct_answer': '', 'explanation': 'Choose Beta.',
                    'lecture': 'Observe the supplied choices.'} for k in payload}
    monkeypatch.setattr(language, 'model_translate', translated)
    activity.client.post(activity.prefix + '/submit', headers=activity.headers,
                         json={'answers': activity.answers})
    assert not calls
    data = poll_review(activity)
    # Identical source explanations across this fixture share one cached translation.
    assert len(calls) == 1 and not data['review_translation_pending']
    assert all(r['explanation'] == 'Choose Beta.' for r in data['results'])
    assert all(r['correct_answer'] == 'B. Beta' for r in data['results'])
    activity.client.get(activity.prefix, headers=activity.headers)
    activity.client.post(activity.prefix + '/review', headers=activity.headers)
    assert len(calls) == 1


def test_unavailable_review_is_observable_and_has_no_submission_side_effect(activity, monkeypatch):
    async def fail(*args): raise TimeoutError('Synthetic provider failure')
    monkeypatch.setattr(language, 'model_translate', fail)
    activity.client.post(activity.prefix + '/submit', headers=activity.headers,
                         json={'answers': activity.answers})
    value = poll_review(activity)
    assert value['outcome'] == 'submitted' and value['review_translation_pending']
    assert value['review_translation_failed']
    assert value['answers'] == activity.answers
    assert all(x['explanation'] is None for x in value['results'])


def test_review_requires_owner_access_and_completed_submission(activity):
    assert activity.client.post(activity.prefix + '/review').status_code == 401
    assert activity.client.post(activity.prefix + '/review', headers={'Authorization':'Bearer other'}).status_code in {403,409}
    assert activity.client.post(activity.prefix + '/review', headers={'Authorization':'Bearer parent'}).status_code == 403
    assert activity.client.post(activity.prefix + '/review', headers=activity.headers).status_code == 409


def test_only_one_uncached_item_is_translated_per_review_step(ready, monkeypatch):
    calls = []
    async def translated(user,payload,lang):
        calls.append(payload)
        v=payload['0']
        return {'0': {'correct_answer':v['correct_answer'], 'explanation':'Explanation '+v['explanation'][-1], 'lecture':''}}
    monkeypatch.setattr(language,'model_translate',translated)
    result={'outcome':'submitted','results':[{'correct_answer':'A','explanation':'解释'+str(i),'lecture':''}for i in range(3)]}
    with open_database(ready.db)as c:
        first=language.localize_review(c,'synthetic',result,'en',prepare_next=True)
        assert len(calls)==1 and first['review_translation_pending']
        assert first['results'][0]['explanation']=='Explanation 0'
        assert first['results'][1]['explanation'] is None
        second=language.localize_review(c,'synthetic',result,'en',prepare_next=True)
        assert len(calls)==2 and second['review_translation_pending']
        third=language.localize_review(c,'synthetic',result,'en',prepare_next=True)
        assert len(calls)==3 and not third['review_translation_pending']


def test_translation_budget_finishes_before_proxy_deadline(ready, monkeypatch):
    async def slow(*args):await asyncio.sleep(60)
    monkeypatch.setattr(language,'model_translate',slow)
    monkeypatch.setattr(language,'TRANSLATION_REQUEST_TIMEOUT_SECONDS',0.01)
    with open_database(ready.db)as c:
        with pytest.raises(HTTPException)as error:
            language.translate(c,'synthetic',{'text':'中文'},'en',variant='review')
        assert error.value.status_code==503
        assert c.execute('SELECT count(*) FROM learning_translations').fetchone()[0]==0


def test_background_review_survives_foreground_deadline_and_deduplicates_polls(activity,monkeypatch):
    started=threading.Event();release=threading.Event();calls=[]
    async def slower_than_http_budget(user,payload,lang):
        calls.append(payload);started.set()
        while not release.is_set():await asyncio.sleep(.005)
        return {'0':{'correct_answer':'','explanation':'Choose Beta.','lecture':'Observe the supplied choices.'}}
    monkeypatch.setattr(language,'model_translate',slower_than_http_budget)
    monkeypatch.setattr(language,'TRANSLATION_REQUEST_TIMEOUT_SECONDS',.03)
    monkeypatch.setattr(language,'REVIEW_JOB_TIMEOUT_SECONDS',2,raising=False)
    activity.client.post(activity.prefix+'/submit',headers=activity.headers,json={'answers':activity.answers})
    try:
        with ThreadPoolExecutor(max_workers=1)as requests:
            call=requests.submit(activity.client.post,activity.prefix+'/review',headers=activity.headers)
            response=call.result(timeout=1)
        assert started.wait(1)
        assert response.status_code==200
        assert response.json()['review_translation_pending']
        assert not response.json()['review_translation_failed']
        time.sleep(.07)  # Exceed the foreground budget while model work remains active.
        for _ in range(8):
            value=activity.client.post(activity.prefix+'/review',headers=activity.headers).json()
            assert value['review_translation_pending']and not value['review_translation_failed']
        assert len(calls)==1
    finally:release.set()
    result=poll_review(activity)
    assert not result['review_translation_pending']and len(calls)==1
    assert result['answers']==activity.answers
    with open_database(activity.db)as c:
        assert c.execute('SELECT count(*) FROM learning_session_results WHERE session_id=?',(activity.paper['id'],)).fetchone()[0]==1


def test_background_timeout_is_observable_and_retry_can_recover(activity,monkeypatch):
    async def slow(*args):await asyncio.sleep(10)
    monkeypatch.setattr(language,'model_translate',slow)
    monkeypatch.setattr(language,'REVIEW_JOB_TIMEOUT_SECONDS',.02)
    activity.client.post(activity.prefix+'/submit',headers=activity.headers,json={'answers':activity.answers})
    failed=poll_review(activity)
    assert failed['review_translation_failed']and failed['answers']==activity.answers
    async def recover(user,payload,lang):
        return {'0':{'correct_answer':'','explanation':'Choose Beta.','lecture':'Observe the supplied choices.'}}
    monkeypatch.setattr(language,'model_translate',recover)
    recovered=poll_review(activity)
    assert not recovered['review_translation_pending']
    assert recovered['answers']==activity.answers


def test_background_capacity_has_no_unbounded_queue_or_duplicate_learner_work(ready,monkeypatch):
    release=threading.Event();calls=[];pending=[]
    async def blocked(user,payload,lang):
        calls.append(user)
        while not release.is_set():await asyncio.sleep(.005)
        return {'0':{'correct_answer':'','explanation':'Explanation '+payload['0']['explanation'][-1],'lecture':''}}
    monkeypatch.setattr(language,'model_translate',blocked)
    source=lambda n:{'0':{'correct_answer':'','explanation':'解释'+str(n),'lecture':''}}
    try:
        with open_database(ready.db)as c:
            language._poll_review_translation(c,'first',source(1),'en')
            language._poll_review_translation(c,'first',source(2),'en')
            language._poll_review_translation(c,'second',source(3),'en')
            for _ in range(8):language._poll_review_translation(c,'third',source(4),'en')
            with language._review_lock:
                pending=[(key,future)for key,(future,_)in language._review_jobs.items()if not future.done()]
            assert len(pending)==2
            assert {key[1]for key,_ in pending}=={'first','second'}
    finally:
        release.set()
        for _,future in pending:future.result(timeout=2)
    assert sorted(calls)==['first','second']
