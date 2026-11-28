-- Navigation and translation metadata never confer mastery or approval.
CREATE TABLE course_classifications (
 course_version_id TEXT PRIMARY KEY REFERENCES course_versions(id),
 category TEXT NOT NULL CHECK(category IN ('core','stem','ap','explore')),
 discipline TEXT NOT NULL,
 stages_json TEXT NOT NULL,
 language_policy TEXT NOT NULL CHECK(language_policy IN ('multilingual','english_only','chinese_only'))
);
CREATE TABLE course_source_topics (
 course_version_id TEXT NOT NULL,
 library TEXT NOT NULL,
 subject_filter TEXT NOT NULL,
 topics_json TEXT NOT NULL,
 PRIMARY KEY(course_version_id,library,subject_filter),
 FOREIGN KEY(course_version_id,library,subject_filter) REFERENCES course_material_sources(course_version_id,library,subject_filter)
);
CREATE TABLE learning_translations (
 source_hash TEXT NOT NULL,
 language TEXT NOT NULL CHECK(language IN ('en','zh','zh-Hant')),
 variant TEXT NOT NULL,
 translation_json TEXT NOT NULL,
 created_at REAL NOT NULL,
 PRIMARY KEY(source_hash,language,variant)
);
