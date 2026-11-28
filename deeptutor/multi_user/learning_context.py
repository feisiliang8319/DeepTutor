"""Resolve server-owned shared course context for Chat turns."""
import json
import os
from pathlib import Path
import re
import sqlite3
from deeptutor.education.application import learning_sessions as learning, course_taxonomy as taxonomy

ALIASES={
 'cv-english-grammar-1.0.0':['英语语法','英語語法','english grammar','grammar','grammer'],
 'cv-ccss-g4-1.0.0':['四年级数学','四年級數學','四年级','四年級','grade 4 math','fourth grade math'],
 'cv-math-advanced-1.0.0':['竞赛数学','競賽數學','进阶数学','進階數學','competition math','advanced math'],
 'cv-math-puzzles-1.0.0':['数学趣题','數學趣題','math puzzles'],
 'cv-hist-apworld-1.0.0':['AP世界史','AP 世界史','ap world history'],
 'cv-science-inquiry-1.0.0':['自然科学','自然科學','natural science'],
 'cv-language-skills-1.0.0':['语言与阅读','語言與閱讀','language and reading','english language arts','英语','英語','ELA'],
 'cv-stem-physics-1.0.0':['物理','physics'],
 'cv-stem-chemistry-1.0.0':['化学','化學','chemistry'],
 'cv-stem-biology-1.0.0':['生物','biology'],
 'cv-history-sources-1.0.0':['历史与社会','歷史與社會','history and social studies'],
}


def resolve(user_id, text, allowed, preferred_language='en'):
    configured=os.environ.get('TEACHING_EDUCATION_DB')
    if not configured: return None
    path=Path(configured).expanduser().resolve()
    if not path.is_file(): raise RuntimeError('The course selection database is unavailable')
    conn=sqlite3.connect(str(path),isolation_level=None);conn.row_factory=sqlite3.Row
    try:
        current=learning.selection(conn,user_id);value=current['selection']
        request=bool(re.search(r'(开始|開始|学习|學習|复习|複習|start|study|learn|review)',text,re.I))
        matches=[]
        if request:
            for version,aliases in ALIASES.items():
                for alias in aliases:
                    if alias.casefold() in text.casefold(): matches.append((len(alias),version))
        requested_stage=next((stage for pattern,stage in ((r'小学|小學|elementary','elementary'),(r'初中|middle school','middle'),(r'高中|high school','high')) if re.search(pattern,text,re.I)),None) if request else None
        if matches:
            matches.sort(reverse=True);version=matches[0][1]
            if not value or value['course_version_id']!=version or (requested_stage and requested_stage!=value.get('stage')):
                courses=learning.catalog(conn,path.parent/'content-stock',allowed)['courses']
                course=next((c for c in courses if c['course_version_id']==version),None)
                if course and course['sources']:
                    source=course['sources'][0]
                    value={'course_version_id':version,'library':source['library'],'subject':source['subject'],'unit':'','grade':'','difficulty':'','stage':requested_stage or ''}
                    value=taxonomy.normalize(conn,value,preferred_language=preferred_language)
                    learning.save_selection(conn,user_id,value,current['revision'])
        if not value: return None
        value=taxonomy.normalize(conn,value,preferred_language=preferred_language)
        course=conn.execute("SELECT c.title,c.level FROM course_versions v JOIN courses c ON c.id=v.course_id WHERE v.id=? AND v.status='active'",(value['course_version_id'],)).fetchone()
        if course is None: raise RuntimeError('Selected course is no longer available; select another course')
        from deeptutor.education.application.curriculum_catalog import bindings
        _,sources=bindings(conn,value['course_version_id'],allowed)
        if value['library']!=learning.BANK:
            sources=[s for s in sources if s['library']==value['library'] and s['subject_filter']==value['subject']]
            if not sources: raise RuntimeError('Selected course source is unavailable')
        grammar_context={}
        from deeptutor.education.application import grammar_course as grammar
        if value['course_version_id']==grammar.VERSION:
            grammar_context=grammar.chat_context(path.parent/'content-stock',value['stage'],value.get('unit',''))
        return {**({'grammar_course':grammar_context} if grammar_context else {}),**taxonomy.context(conn,value),'title':taxonomy.DISPLAY_TITLES.get(value['course_version_id'],course['title']),'level':course['level'],
                'knowledge_bases':[] if grammar_context else ['admin:kb:'+s['library'] for s in sources]}
    finally: conn.close()
