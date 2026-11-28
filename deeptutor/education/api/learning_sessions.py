"""Native-account boundary for shared selection and independent learning activities."""
import json
from pathlib import Path
from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field
from typing import Literal
from .curriculum import allowed_libraries
from ..application import learning_sessions as engine, curriculum_catalog as materials, course_taxonomy as taxonomy, content_language as language


class Selection(BaseModel):
    course_version_id: str = Field(max_length=120)
    library: str = Field(max_length=100)
    subject: str = Field(default='',max_length=100)
    unit: str = Field(default='',max_length=300)
    grade: str = Field(default='',max_length=30)
    difficulty: str = Field(default='',max_length=80)
    stage: str = Field(default='',max_length=30)
    language: str = Field(default='',max_length=20)


class SelectionWrite(Selection):
    revision: int = Field(ge=0)


class Start(Selection):
    purpose: Literal['practice','quiz']
    kind: Literal['checkin','daily','unit'] = 'checkin'


class Answers(BaseModel):
    answers: dict[str,str] = Field(max_length=35)
    revision: int = Field(default=0,ge=0)


def guard(conn, user_id, path, method):
    learner=conn.execute('SELECT id FROM learner_profiles WHERE deep_tutor_user_id=?',(user_id,)).fetchone()
    quiz=engine.current_quiz(conn,learner[0]) if learner else None
    if not quiz: return
    prefix='/api/edu/learning-sessions/'+quiz[0]
    if (method,path) in {('GET','/api/edu/people'),('GET','/api/edu/learning-sessions/active'),
                        ('GET',prefix),('PUT',prefix+'/draft'),('POST',prefix+'/submit'),('POST',prefix+'/abandon')}:
        return
    if method=='GET' and path.startswith(prefix+'/images/'): return
    if method=='GET' and path.startswith('/api/edu/figures/'):
        row=engine.owned(conn,quiz[0],learner[0]);figures={q.get('bank_figure') for q in json.loads(row['questions_json'])}
        if path.removeprefix('/api/edu/figures/') in figures: return
    raise HTTPException(423,'Please finish or end your current Quiz before opening learning assistance.')


def register(app, *, connect):
    def access(request, *, write=False):
        actor=getattr(request.state,'education_account',None)
        allowed=allowed_libraries(actor)
        if actor.role!='student': raise HTTPException(403,'Learning activities belong to the signed-in student')
        from deeptutor.multi_user.teaching_grants import effective
        if 'quiz' not in effective(actor.user_id).features and write: raise HTTPException(403,'Learning exercises are not enabled for this account')
        return actor,allowed

    def scope(conn,request,*,write=False):
        actor,allowed=access(request,write=write)
        learner=conn.execute('SELECT id FROM learner_profiles WHERE deep_tutor_user_id=?',(actor.user_id,)).fetchone()
        if learner is None: raise HTTPException(409,'The student learning profile is unavailable')
        root=Path(conn.execute('PRAGMA database_list').fetchone()[2]).parent/'content-stock'
        return actor,allowed,learner[0],root

    def authorize(conn,row,root,allowed):
        selection=json.loads(row['selection_json'])
        # Source revocation must apply to saved sessions as well as new ones.
        if selection['library']!=engine.BANK:
            materials._authorized_source(conn,row['course_version_id'],selection['library'],selection['subject'],allowed)
        else:
            materials.bindings(conn,row['course_version_id'],allowed)

    @app.get('/api/edu/learning/catalog')
    def catalog(request:Request, stage:str|None=None):
        conn=connect()
        try:
            actor,allowed,_,root=scope(conn,request)
            if stage is not None and stage not in taxonomy.STAGES:raise HTTPException(400,'Invalid school stage')
            current=engine.selection(conn,actor.user_id)
            if current['selection']:current['selection']=taxonomy.normalize(conn,current['selection'],preferred_language=language.preferred_language(actor.user_id))
            return {**engine.catalog(conn,root,allowed,stage or (current['selection'] or {}).get('stage')),**current}
        finally: conn.close()

    @app.put('/api/edu/learning/selection')
    def save_selection(body:SelectionWrite,request:Request):
        conn=connect()
        try:
            actor,allowed,_,root=scope(conn,request)
            data=body.model_dump()
            data['language']=data['language'] or language.preferred_language(actor.user_id)
            value=engine.validate_selection(conn,root,allowed,data)
            return engine.save_selection(conn,actor.user_id,value,body.revision)
        finally: conn.close()

    @app.get('/api/edu/learning-sessions/active')
    def active(request:Request):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request)
            row=conn.execute('SELECT s.* FROM learning_sessions s LEFT JOIN learning_session_results r ON r.session_id=s.id WHERE s.learner_id=? AND r.session_id IS NULL ORDER BY s.created_at LIMIT 1',(learner,)).fetchone()
            if row: authorize(conn,row,root,allowed)
            return {'session':engine.public_session(conn,row) if row else None}
        finally: conn.close()

    @app.get('/api/edu/learning-sessions/recent')
    def recent(request:Request):
        conn=connect()
        try:
            _,_,learner,_=scope(conn,request)
            return {'sessions':[dict(r) for r in conn.execute('SELECT s.id,s.purpose,c.title,r.outcome,r.submitted_at FROM learning_sessions s JOIN learning_session_results r ON r.session_id=s.id JOIN course_versions v ON v.id=s.course_version_id JOIN courses c ON c.id=v.course_id WHERE s.learner_id=? ORDER BY r.submitted_at DESC LIMIT 10',(learner,))]}
        finally: conn.close()

    @app.post('/api/edu/learning-sessions')
    def start(body:Start,request:Request):
        conn=connect()
        try:
            actor,allowed,learner,root=scope(conn,request,write=True)
            data=body.model_dump();data['language']=data['language'] or language.preferred_language(actor.user_id)
            return engine.create(conn,root,allowed,learner,data,body.purpose,body.kind,prepare_questions=lambda questions,lang:language.prepare_questions(conn,actor.user_id,questions,lang))
        finally: conn.close()

    @app.get('/api/edu/learning-sessions/{identity}')
    def read(identity:str,request:Request):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            result=engine.public_session(conn,row)
            return language.localize_review(conn,request.state.education_account.user_id,result,result['selection'].get('language','en'))
        finally: conn.close()

    @app.put('/api/edu/learning-sessions/{identity}/draft')
    def draft(identity:str,body:Answers,request:Request):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request,write=True);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            return engine.draft(conn,row,body.answers,body.revision)
        finally: conn.close()

    @app.post('/api/edu/learning-sessions/{identity}/submit')
    def submit(identity:str,body:Answers,request:Request):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request,write=True);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            result=engine.submit(conn,root,row,body.answers)
            return language.localize_review(conn,request.state.education_account.user_id,result,result['selection'].get('language','en'))
        finally: conn.close()

    @app.post('/api/edu/learning-sessions/{identity}/abandon')
    def abandon(identity:str,body:Answers,request:Request):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request,write=True);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            return engine.submit(conn,root,row,body.answers,abandon=True)
        finally: conn.close()

    @app.post('/api/edu/learning-sessions/{identity}/review')
    def review(identity:str,request:Request):
        conn=connect()
        try:
            actor,allowed,learner,root=scope(conn,request)
            row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            result=engine.public_session(conn,row)
            if result['outcome']!='submitted':raise HTTPException(409,'Submit the complete set before opening explanations')
            return language.localize_review(conn,actor.user_id,result,result['selection'].get('language','en'),prepare_next=True,background=True)
        finally:conn.close()

    @app.get('/api/edu/learning-sessions/{identity}/hints/{question}')
    def hint(identity:str,question:str,request:Request):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            result=engine.hint(conn,root,row,question)
            lang=json.loads(row['selection_json']).get('language','en')
            return language.translate(conn,request.state.education_account.user_id,result,lang,variant='hint')
        finally: conn.close()

    @app.post('/api/edu/learning-sessions/{identity}/explanation')
    def explanation(identity:str,request:Request):
        conn=connect()
        try:
            actor,allowed,learner,root=scope(conn,request,write=True);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            result=engine.public_session(conn,row)
            result=language.localize_review(conn,actor.user_id,result,result['selection'].get('language','en'))
            if result.get('review_translation_pending'):raise HTTPException(503,'Review translation is not ready; answers have been saved. Please retry.')
            if result['outcome']!='submitted': raise HTTPException(409,'Submit the complete set before opening explanations')
            old=engine.selection(conn,actor.user_id)
            selected={k:v for k,v in json.loads(row['selection_json']).items() if k!='kind'}
            engine.save_selection(conn,actor.user_id,selected,old['revision'])
            from ..application.quiz_chat import handoff
            values=[{**r,'prompt':r['prompt']+'\n\n'+'\n\n'.join(o['label']+'. '+o['text'] for o in r.get('choices',[]))+'\n\n'+'\n'.join('![Question figure]('+f['url']+')' for f in r.get('figures',[]) if f['field']!='explanation'),
                     'correct_answer':r['correct_answer'] or 'Source under correction',
                     'explanation':(r['explanation'] or '')+'\n\n'+(r['lecture'] or '')+'\n\n'+'\n'.join('![Explanation figure]('+f['url']+')' for f in r.get('figures',[]) if f['field']=='explanation')} for r in result['results']]
            return handoff(conn,learner,identity,values,reference_only=True,language_override=result['selection'].get('language'))
        finally: conn.close()

    @app.get('/api/edu/learning-sessions/{identity}/images/{question}/{kind}/{key}')
    def image(identity:str,question:str,kind:str,key:str,request:Request,field:str|None=None):
        conn=connect()
        try:
            _,allowed,learner,root=scope(conn,request);row=engine.owned(conn,identity,learner);authorize(conn,row,root,allowed)
            q=next((q for q in json.loads(row['questions_json']) if q['id']==question),None)
            if q is None: raise HTTPException(404,'Image not found')
            attached_saved=[f for f in q['figures'] if f['kind']==kind and f['key']==key]
            if field is not None:attached_saved=[f for f in attached_saved if f['field']==field]
            # Legacy URLs without a role may serve an attached prompt copy of
            # the identical image, even when explanation was enumerated first.
            binding=next((f for f in attached_saved if f['field']!='explanation'),attached_saved[0] if attached_saved else None)
            if binding is None: raise HTTPException(404,'Image not attached to question')
            ended=conn.execute("SELECT 1 FROM learning_session_results WHERE session_id=? AND outcome='submitted'",(identity,)).fetchone()
            if binding['field']=='explanation' and not ended: raise HTTPException(403,'Solution images are available after submission')
            if engine.unavailable_now(conn,root,row,q): raise HTTPException(409,'This source is being corrected')
            if 'resource_ref' in q:
                from ..application.content_resources import read_record
                original=read_record(root,q['resource_ref'],question)
                if original.get('library')!=q['library']:
                    raise HTTPException(503,'Saved source library binding changed')
                from ..application.content_resources import bindings
                attached=[b for k,v,b,_ in bindings(original) if k==kind and v==key]
                if not any(b.get('field','prompt')==binding['field'] for b in attached):
                    raise HTTPException(503,'Saved image semantic binding changed')
                data=materials.figure_data(original,None,identity=question,kind=kind,key=key,
                                           resource_root=root,legacy_fallback=False,image_field=binding['field'])
            else:
                # Explicit compatibility for immutable sessions issued before archival.
                folder=root/'snapshots'/q['snapshot_id']
                with materials._db(folder) as db:
                    original=json.loads(db.execute('SELECT data_json FROM records WHERE id=?',(question,)).fetchone()[0])
                data=materials.figure_data(original,folder,identity=question,kind=kind,key=key,image_field=binding['field'])
            return Response(data,media_type='image/png',headers={'Cache-Control':'private, no-store'})
        finally: conn.close()
