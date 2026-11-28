"""Single curriculum taxonomy used by materials, Chat, Practice and Quiz.

A classification describes navigation. Empty courses stay visibly empty; no
source grade, formal readiness, or learner placement is inferred from it.
"""
import json
import re
from fastapi import HTTPException
from deeptutor.education.storage.sqlite import transaction

LANGUAGES=('en','zh','zh-Hant')
STAGES={
 'elementary':{'title':'Elementary school','grades':list(range(1,6))},
 'middle':{'title':'Middle school','grades':list(range(6,9))},
 'high':{'title':'High school','grades':list(range(9,13))},
}
CATEGORIES=(
 {'id':'core','title':'Core subjects','stages':list(STAGES),'disciplines':[
  {'id':'mathematics','title':'Mathematics'}, {'id':'ela','title':'English Language Arts'},
  {'id':'english_grammar','title':'English Grammar'},
  {'id':'social_studies','title':'Social Studies'}, {'id':'science','title':'Science'}]},
 {'id':'stem','title':'STEM courses','stages':list(STAGES),'disciplines':[
  {'id':'physics','title':'Physics'},{'id':'chemistry','title':'Chemistry'},
  {'id':'biology','title':'Biology'},{'id':'computer_science','title':'Computer Science'}]},
 {'id':'ap','title':'AP courses','stages':['high'],'disciplines':[
  {'id':'ap_courses','title':'AP courses'}]},
 {'id':'explore','title':'Competitions & frontier subjects','stages':list(STAGES),'disciplines':[
  {'id':'math_competitions','title':'Mathematics competitions'},
  {'id':'problem_solving','title':'Mathematical problem solving'},
  {'id':'ai','title':'Artificial Intelligence'},{'id':'robotics','title':'Robotics'},
  {'id':'llm','title':'Large Language Models'}]},
)
# Existing course versions and academic records retain their identities.
CLASSIFICATIONS={
 'cv-english-grammar-1.0.0':('core','english_grammar',list(STAGES),'english_only'),
 'cv-ccss-g4-1.0.0':('core','mathematics',['elementary'],'multilingual'),
 'cv-language-skills-1.0.0':('core','ela',list(STAGES),'english_only'),
 'cv-history-sources-1.0.0':('core','social_studies',list(STAGES),'multilingual'),
 'cv-science-inquiry-1.0.0':('core','science',list(STAGES),'multilingual'),
 'cv-hist-apworld-1.0.0':('ap','ap_courses',['high'],'multilingual'),
 'cv-math-advanced-1.0.0':('explore','math_competitions',list(STAGES),'multilingual'),
 'cv-math-puzzles-1.0.0':('explore','problem_solving',list(STAGES),'multilingual'),
 **{f'cv-stem-{subject}-1.0.0':('stem',subject,list(STAGES),'multilingual') for subject in ('physics','chemistry','biology','computer_science')},
 **{f'cv-frontier-{subject}-1.0.0':('explore',subject,list(STAGES),'multilingual') for subject in ('ai','robotics','llm')},
}
DISPLAY_TITLES={'cv-language-skills-1.0.0':'English Language Arts','cv-science-inquiry-1.0.0':'Science','cv-history-sources-1.0.0':'Social Studies'}
NEW_COURSES=tuple(
 (f'course-stem-{key}',f'cv-stem-{key}-1.0.0',title,key,'Multi-grade',f'stem-{key}',
  'Subject study by source grade; available materials do not imply a complete curriculum',
  (('scienceqa','natural science'),) if key!='computer_science' else ())
 for key,title in [('physics','Physics'),('chemistry','Chemistry'),('biology','Biology'),('computer_science','Computer Science')]
)+tuple(
 (f'course-frontier-{key}',f'cv-frontier-{key}-1.0.0',title,key,'Enrichment',f'frontier-{key}',
  'Course structure is available; teaching materials and exercises are being prepared',())
 for key,title in [('ai','Artificial Intelligence'),('robotics','Robotics'),('llm','Large Language Models')]
)


def available(conn):
 return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='course_classifications'").fetchone())


def publish(conn):
 if not available(conn):raise HTTPException(503,'Course taxonomy migration is unavailable')
 with transaction(conn):
  for version,(category,discipline,stages,policy) in CLASSIFICATIONS.items():
   if not conn.execute('SELECT 1 FROM course_versions WHERE id=?',(version,)).fetchone():continue
   conn.execute('INSERT INTO course_classifications VALUES(?,?,?,?,?) ON CONFLICT(course_version_id) DO UPDATE SET category=excluded.category,discipline=excluded.discipline,stages_json=excluded.stages_json,language_policy=excluded.language_policy',(version,category,discipline,json.dumps(stages),policy))
   if category=='stem' and discipline in {'physics','chemistry','biology'}:
    for lib,subject in conn.execute('SELECT library,subject_filter FROM course_material_sources WHERE course_version_id=?',(version,)):
     conn.execute('INSERT INTO course_source_topics VALUES(?,?,?,?) ON CONFLICT(course_version_id,library,subject_filter) DO UPDATE SET topics_json=excluded.topics_json',(version,lib,subject,json.dumps([discipline])))


def describe(conn, version):
 row=conn.execute('SELECT * FROM course_classifications WHERE course_version_id=?',(version,)).fetchone() if available(conn) else None
 if row:
  result={'category':row['category'],'discipline':row['discipline'],'stages':json.loads(row['stages_json']),'language_policy':row['language_policy']}
 else:
  values=CLASSIFICATIONS.get(version)
  if values is None:return {'category':None,'discipline':None,'stages':[],'language_policy':'multilingual','languages':list(LANGUAGES)}
  result=dict(zip(('category','discipline','stages','language_policy'),values))
 result['languages']=['en'] if result['language_policy']=='english_only' else ['zh','zh-Hant'] if result['language_policy']=='chinese_only' else list(LANGUAGES)
 return result


def topics(conn, version, library, subject):
 if not available(conn):return ()
 row=conn.execute('SELECT topics_json FROM course_source_topics WHERE course_version_id=? AND library=? AND subject_filter=?',(version,library,subject)).fetchone()
 return tuple(json.loads(row[0])) if row else ()


def grade_number(value):
 match=re.fullmatch(r'(?:grade\s*|g)?(\d{1,2})',str(value or '').strip(),re.I)
 number=int(match[1]) if match else None
 return number if number and 1<=number<=12 else None


def stage_for_grade(value):
 grade=grade_number(value)
 return next((key for key,stage in STAGES.items() if grade in stage['grades']),None)


def normalize(conn, value, *, preferred_language='en'):
 meta=describe(conn,value['course_version_id'])
 if not meta['category']:raise HTTPException(409,'This course has not been classified')
 result=dict(value)
 stage=result.get('stage') or stage_for_grade(result.get('grade')) or meta['stages'][0]
 if stage not in meta['stages']:raise HTTPException(400,'This course is not offered for the selected school stage')
 if result.get('grade') and stage_for_grade(result['grade'])!=stage:raise HTTPException(400,'Source grade does not belong to the selected school stage')
 language=result.get('language') or preferred_language
 if language not in LANGUAGES:raise HTTPException(400,'Unsupported learning language')
 if meta['language_policy']=='english_only':language='en'
 elif meta['language_policy']=='chinese_only' and language=='en':language='zh'
 result.update(stage=stage,language=language)
 return result


def context(conn,value):
 value=normalize(conn,value);meta=describe(conn,value['course_version_id'])
 return {**value,**meta,'stage_title':STAGES[value['stage']]['title'],'school_grades':STAGES[value['stage']]['grades']}


def tree():
 return {'categories':list(CATEGORIES),'stages':[{'id':key,**value} for key,value in STAGES.items()],'languages':list(LANGUAGES)}


def question_in_stage(q,stage,category,version):
 if version=='cv-english-grammar-1.0.0':return stage in q.get('grammar_stages',[])
 if version=='cv-ccss-g4-1.0.0':return stage=='elementary'
 # Competitions use their actual difficulty, not a fabricated school grade.
 if category=='explore':return True
 source_stage=stage_for_grade(q.get('grade'))
 return source_stage is None or source_stage==stage
