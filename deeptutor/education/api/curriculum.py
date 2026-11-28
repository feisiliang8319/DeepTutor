"""Authenticated learning references using the live public-library entitlement."""
from pathlib import Path
from fastapi import HTTPException, Request, Response
from deeptutor.education.application import curriculum_catalog as catalog, content_language as languages, course_taxonomy as taxonomy, family_reviewed
from deeptutor.education.application.learning_sessions import options


def allowed_libraries(actor):
    if actor is None:
        raise HTTPException(401,'Please sign in to read course materials')
    if actor.role not in {'admin','parent','student'}:
        raise HTTPException(403,'A teaching account is required')
    if actor.role=='admin':
        return None
    from deeptutor.multi_user.teaching_grants import effective
    return {ref[len('admin:kb:'):] for ref in effective(actor.user_id).knowledge_bases if ref.startswith('admin:kb:')}


def knowledge_root():
    from deeptutor.multi_user.knowledge_access import admin_kb_base_dir
    return admin_kb_base_dir()


def register(app, *, connect):
    def access(request):
        return allowed_libraries(getattr(request.state,'education_account',None))

    def stock_root(conn):
        path=conn.execute('PRAGMA database_list').fetchone()[2]
        if not path:
            raise HTTPException(503,'Persistent learning catalog required')
        return Path(path).parent/'content-stock'

    @app.get('/api/edu/curriculum')
    def curriculum(request: Request):
        allowed=access(request)
        conn=connect()
        try:
            return catalog.catalog(conn,stock_root(conn),knowledge_root(),allowed)
        finally:
            conn.close()

    @app.post('/api/edu/curriculum/sync')
    def synchronize(request: Request):
        access(request)
        actor=request.state.education_account
        if actor.role!='admin':
            raise HTTPException(403,'Only administrators publish the course catalog')
        conn=connect()
        try:
            return catalog.publish(conn,knowledge_root(),actor=actor.user_id)
        finally:
            conn.close()

    @app.get('/api/edu/curriculum/courses/{version}/records')
    def records(version: str, request: Request, library: str, subject: str='', page: int=0, q: str='', unit: str='', grade: str='', stage: str | None=None):
        allowed=access(request);conn=connect()
        try:
            return catalog.records(conn,stock_root(conn),version=version,library=library,subject_filter=subject,allowed=allowed,page=page,q=q,unit=unit,grade=grade,stage=stage)
        finally:
            conn.close()

    @app.get('/api/edu/curriculum/courses/{version}/records/{identity}')
    def record(version: str, identity: str, request: Request, language: str | None=None):
        allowed=access(request);conn=connect()
        try:
            value=catalog.record(conn,stock_root(conn),version=version,identity=identity,allowed=allowed)
            if language is not None:
                lang=languages.language_for(conn,version,language)
                # Reviewed bilingual material is source-pinned; do not silently translate
                # and present unreviewed wording as the approved teaching version.
                if value.get('source_language_preserved'):
                    value.update(language='source',requested_language=lang)
                    return value
                choices=options(value.get('options'))
                payload={key:str(value.get(key) or '') for key in ('title','prompt','lecture','answer','explanation')}
                payload['options']={o['label']:o['text'] for o in choices}
                if value.get('worked_example'):payload['worked_example']={k:value['worked_example'][k] for k in ('prompt','answer','explanation')}
                translated=languages.translate(conn,request.state.education_account.user_id,payload,lang,variant='material')
                for key in ('title','prompt','lecture','answer','explanation'):
                    if value.get(key) is not None:value[key]=translated[key]
                value['options']=[translated['options'][o['label']] for o in choices]
                if value.get('worked_example'):value['worked_example'].update(translated['worked_example'])
                value['language']=lang
            return value
        finally:
            conn.close()

    @app.get('/api/edu/curriculum/courses/{version}/records/{identity}/images/{kind}/{key}')
    def figure(version: str, identity: str, kind: str, key: str, request: Request):
        allowed=access(request);conn=connect()
        try:
            data=catalog.figure(conn,stock_root(conn),version=version,identity=identity,kind=kind,key=key,allowed=allowed)
            return Response(data,media_type=family_reviewed.MEDIA.get(kind,'image/png'),headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; sandbox"})
        finally:
            conn.close()

    @app.get('/api/edu/curriculum/courses/{version}/documents/{library}/{name}')
    def document(version: str, library: str, name: str, request: Request):
        allowed=access(request);conn=connect()
        try:
            return catalog.document(conn,knowledge_root(),version=version,library=library,name=name,allowed=allowed)
        finally:
            conn.close()
