import json
import sqlite3
import pytest
from fastapi import HTTPException
from deeptutor.education.application import course_taxonomy as taxonomy, curriculum_catalog as materials_api, learning_sessions as learning, content_language as language
from deeptutor.education.storage.sqlite import open_database
from deeptutor.education.tests.test_curriculum_materials import materials,web_db,source_row,SCIENCE,LANGUAGE,GRADE4,protected_state
from deeptutor.education.tests.test_learning_sessions import ready,selected,issue,LEARNER


def test_four_categories_school_stages_and_ap_limit(materials):
    with open_database(materials.db) as conn:
        assert [c['id'] for c in taxonomy.tree()['categories']]==['core','stem','ap','explore']
        assert [taxonomy.stage_for_grade(g) for g in ('grade5','G6','8','grade9','12')]==['elementary','middle','middle','high','high']
        assert taxonomy.stage_for_grade('competition level 4') is None
        assert taxonomy.describe(conn,'cv-hist-apworld-1.0.0')['stages']==['high']
        with pytest.raises(HTTPException):taxonomy.normalize(conn,{'course_version_id':'cv-hist-apworld-1.0.0','stage':'middle'})
        with pytest.raises(HTTPException):taxonomy.normalize(conn,{'course_version_id':GRADE4,'stage':'high'})
        with pytest.raises(HTTPException):taxonomy.normalize(conn,{'course_version_id':SCIENCE,'stage':'middle','grade':'grade4'})


def test_ela_forces_english_and_future_chinese_policy_disallows_english(materials):
    with open_database(materials.db) as conn:
        for requested in ('en','zh','zh-Hant'):
            assert taxonomy.normalize(conn,{'course_version_id':LANGUAGE,'language':requested})['language']=='en'
            assert language.language_for(conn,LANGUAGE,requested)=='en'
        conn.execute("UPDATE course_classifications SET language_policy='chinese_only' WHERE course_version_id=?",(LANGUAGE,))
        assert taxonomy.normalize(conn,{'course_version_id':LANGUAGE,'language':'en'})['language']=='zh'
        assert taxonomy.normalize(conn,{'course_version_id':LANGUAGE,'language':'zh-Hant'})['language']=='zh-Hant'


def test_stem_topic_filter_and_stage_filter_cannot_be_bypassed(materials):
    physics=source_row('physics grade4','scienceqa','natural science',metadata={'subject':'natural science','topic':'physics'})
    chemistry=source_row('chemistry grade4','scienceqa','natural science',metadata={'subject':'natural science','topic':'chemistry'})
    high=source_row('physics grade10','scienceqa','natural science',source_grade='grade10',metadata={'subject':'natural science','topic':'physics'})
    with sqlite3.connect(materials.folder/'catalog.sqlite3') as db:
        for q in (physics,chemistry,high):db.execute('INSERT INTO records VALUES(?,?,?)',(q['id'],q['library'],json.dumps(q)))
    learning.source_pool.cache_clear();materials_api._source_outline.cache_clear()
    version='cv-stem-physics-1.0.0'
    assert dict((course[1],course[7]) for course in taxonomy.NEW_COURSES)[version]==(('scienceqa','natural science'),)
    with open_database(materials.db) as conn:
        data=materials_api.records(conn,materials.stock,version=version,library='scienceqa',subject_filter='natural science',allowed={'scienceqa'},stage='elementary')
        assert [q['id'] for q in data['items']]==[physics['id']]
        with pytest.raises(HTTPException) as e:materials_api.record(conn,materials.stock,version=version,identity=chemistry['id'],allowed={'scienceqa'})
        assert e.value.status_code==403
        source=next(c for c in learning.catalog(conn,materials.stock,{'scienceqa'},'high')['courses'] if c['course_version_id']==version)['sources'][0]
        assert source['count']==1 and source['grades']==['grade10']
        with pytest.raises(HTTPException):learning.validate_selection(conn,materials.stock,{'scienceqa'},{**selected(),'course_version_id':version,'unit':'chemistry'})
        overview=materials_api.catalog(conn,materials.stock,materials.kb,None)
        assert overview['material_count']==8 # STEM views must not double count shared records.


def test_translation_preserves_structure_and_numeric_semantics():
    original={'prompt':'What is $2+3$?','choices':{'A':'4','B':'5'}}
    language.validate(original,{'prompt':'$2+3$ 等於多少？','choices':{'A':'4','B':'5'}})
    with pytest.raises(ValueError):language.validate(original,{'prompt':'$2+4$ 等於多少？','choices':{'A':'4','B':'5'}})
    with pytest.raises(ValueError):language.validate(original,{'prompt':'$2+3$ 等於多少？','choices':{'A':'4','C':'5'}})
    with pytest.raises(ValueError):language.validate_language({'prompt':'This is still English'},'zh')
    with pytest.raises(ValueError):language.validate_language({'prompt':'中文说明'},'en')


def test_issue_translation_has_no_answers_and_cache_is_language_scoped(ready,monkeypatch):
    calls=[]
    async def fake(user,payload,lang):
        calls.append((payload,lang))
        def translated(v):
            if isinstance(v,dict):return {k:translated(x) for k,x in v.items()}
            return '學習：'+v if lang=='zh-Hant' else '学习：'+v
        return translated(payload)
    monkeypatch.setattr(language,'model_translate',fake)
    with open_database(ready.db) as conn:
        q={'id':'q','prompt':'Choose 2 objects','choices':[{'label':'A','text':'2 cubes'},{'label':'B','text':'3 cubes'}],'answer':'ANSWER_SECRET','explanation':'EXPLANATION_SECRET','unit':'physics'}
        a=language.prepare_questions(conn,'synthetic',[q],'zh-Hant')
        assert a[0]['prompt']==q['prompt'] and a[0]['answer']=='ANSWER_SECRET'
        assert a[0]['presentation']['language']=='zh-Hant'
        language.prepare_questions(conn,'synthetic',[q],'zh-Hant');assert len(calls)==1
        language.prepare_questions(conn,'synthetic',[q],'zh');assert len(calls)==2
        assert 'ANSWER_SECRET' not in json.dumps(calls) and 'EXPLANATION_SECRET' not in json.dumps(calls)


def test_failed_translation_does_not_issue_or_start_quiz_clock(ready):
    with open_database(ready.db) as conn:
        before=protected_state(conn)
        def fail(questions,lang):raise HTTPException(503,'Unavailable')
        with pytest.raises(HTTPException):learning.create(conn,ready.stock,{'scienceqa'},LEARNER,{**selected(),'language':'zh'},'quiz','checkin',prepare_questions=fail)
        assert conn.execute('SELECT count(*) FROM learning_sessions').fetchone()[0]==0
        assert protected_state(conn)==before


def test_chat_language_course_overrides_interface_language(materials,monkeypatch):
    from deeptutor.multi_user.learning_context import resolve
    monkeypatch.setenv('TEACHING_EDUCATION_DB',str(materials.db))
    context=resolve('synthetic','开始学习 English Language Arts',{'scienceqa'},preferred_language='zh-Hant')
    assert context['language']=='en' and context['language_policy']=='english_only'
    assert context['category']=='core' and context['discipline']=='ela'


def test_chat_explicit_school_stage_updates_shared_selection(materials,monkeypatch):
    from deeptutor.multi_user.learning_context import resolve
    monkeypatch.setenv('TEACHING_EDUCATION_DB',str(materials.db))
    first=resolve('synthetic','开始学习高中物理',{'scienceqa'})
    assert first['stage']=='high'
    second=resolve('synthetic','开始学习初中物理',{'scienceqa'})
    assert second['stage']=='middle'


def test_review_translation_failure_keeps_saved_result_visible_as_pending(materials,monkeypatch):
    def fail(*args,**kwargs):raise HTTPException(503,'Unavailable')
    monkeypatch.setattr(language,'translate',fail)
    result={'id':'saved-session','outcome':'submitted','results':[{'correct_answer':'A','explanation':'Source explanation','lecture':'Source concept'}]}
    with open_database(materials.db) as conn:
        localized=language.localize_review(conn,'synthetic',result,'zh')
        assert localized['id']=='saved-session' and localized['outcome']=='submitted'
        assert localized['review_translation_pending']
        assert len(localized['results'])==1
        assert all(localized['results'][0][k] is None for k in ('correct_answer','explanation','lecture'))


def test_translation_uses_student_teaching_route_and_restores_context(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from deeptutor.multi_user import identity,teaching_policy,teaching_grants,teaching_routing,model_access,context
    from deeptutor.services.config import provider_runtime
    from deeptutor.services.model_selection import runtime
    from deeptutor.services.llm import provider_factory
    choice=teaching_policy.ModelChoice(profile_id='test-profile',model_id='test-model')
    policy=teaching_policy.TeachingPolicy(teacher_model=choice)
    cfg=SimpleNamespace(model='test-model',reasoning_effort=None)
    monkeypatch.setattr(identity,'get_user_by_id',lambda _:('synthetic',{'role':'student'}))
    monkeypatch.setattr(teaching_policy,'read',lambda:(policy,1))
    monkeypatch.setattr(teaching_policy,'choose_model',lambda *args,**kw:choice)
    monkeypatch.setattr(teaching_grants,'effective',lambda _:teaching_grants.Access(models=[choice]))
    monkeypatch.setattr(model_access,'admin_catalog',lambda:{})
    monkeypatch.setattr(provider_runtime,'resolve_llm_runtime_config',lambda **kw:cfg)
    monkeypatch.setattr(runtime,'llm_config_from_resolved',lambda c:c)
    class Provider:
        async def chat(self,**kwargs):
            assert context.get_current_user().id=='synthetic-student'
            assert teaching_policy.current_turn_policy()==policy
            assert kwargs['messages'][1]['role']=='user'
            return SimpleNamespace(content='{"prompt":"力是什么？"}',finish_reason='stop')
    def teaching_provider(c, *, access_check):
        assert access_check is language._translation_access
        return Provider()
    monkeypatch.setattr(teaching_routing,'build_teaching_provider',teaching_provider)
    def unexpected(*args):raise AssertionError('Bypassed teaching route')
    monkeypatch.setattr(provider_factory,'get_runtime_provider',unexpected)
    previous=context.get_current_user_or_none()
    result=asyncio.run(language.model_translate('synthetic-student',{'prompt':'What is force?'},'zh'))
    assert result=={'prompt':'力是什么？'} and context.get_current_user_or_none()==previous
    with pytest.raises(RuntimeError):teaching_policy.current_turn_policy()


def test_translated_multiple_choice_answer_reuses_issued_choice(materials,monkeypatch):
    captured=[]
    def translate(conn,user,payload,lang,**kw):captured.append(payload);return payload
    monkeypatch.setattr(language,'translate',translate)
    result={'results':[{'reference_choice_label':'B','choices':[{'label':'B','text':'橡膠玩具'}],'correct_answer':'rubber toy','explanation':'','lecture':''}]}
    with open_database(materials.db) as conn:
        localized=language.localize_review(conn,'synthetic',result,'zh-Hant')
    assert localized['results'][0]['correct_answer']=='B. 橡膠玩具'
    assert captured[0]['0']['correct_answer']==''
