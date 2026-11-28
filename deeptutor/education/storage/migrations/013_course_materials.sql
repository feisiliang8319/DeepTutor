-- Learning references and assessment approval have separate lifecycles.
-- A live source binding never publishes an assessment item or changes mastery.
CREATE TABLE IF NOT EXISTS course_curricula (
  course_version_id TEXT PRIMARY KEY REFERENCES course_versions(id),
  curriculum_key TEXT NOT NULL,
  scope_note TEXT NOT NULL,
  published_at TEXT NOT NULL,
  published_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS course_material_sources (
  course_version_id TEXT NOT NULL REFERENCES course_versions(id),
  library TEXT NOT NULL,
  subject_filter TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(course_version_id, library, subject_filter)
);
