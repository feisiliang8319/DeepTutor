-- Shared selection is navigation context, never a placement or mastery claim.
CREATE TABLE learning_selections (
 user_id TEXT PRIMARY KEY, selection_json TEXT NOT NULL, revision INTEGER NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE learning_sessions (
 id TEXT PRIMARY KEY, learner_id TEXT NOT NULL REFERENCES learner_profiles(id),
 course_version_id TEXT NOT NULL REFERENCES course_versions(id),
 purpose TEXT NOT NULL CHECK(purpose IN ('practice','quiz')),
 selection_json TEXT NOT NULL, questions_json TEXT NOT NULL,
 created_at REAL NOT NULL, deadline REAL
);
CREATE INDEX learning_sessions_owner ON learning_sessions(learner_id,created_at);
CREATE TABLE learning_session_drafts (
 session_id TEXT PRIMARY KEY REFERENCES learning_sessions(id), answers_json TEXT NOT NULL,
 revision INTEGER NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE learning_session_results (
 session_id TEXT PRIMARY KEY REFERENCES learning_sessions(id),
 outcome TEXT NOT NULL CHECK(outcome IN ('submitted','abandoned')),
 answers_json TEXT NOT NULL, results_json TEXT NOT NULL, submitted_at REAL NOT NULL
);
CREATE TRIGGER learning_sessions_no_update BEFORE UPDATE ON learning_sessions BEGIN SELECT RAISE(ABORT,'Learning sessions are immutable'); END;
CREATE TRIGGER learning_sessions_no_delete BEFORE DELETE ON learning_sessions BEGIN SELECT RAISE(ABORT,'Learning sessions are immutable'); END;
CREATE TRIGGER learning_results_no_update BEFORE UPDATE ON learning_session_results BEGIN SELECT RAISE(ABORT,'Learning results are immutable'); END;
CREATE TRIGGER learning_results_no_delete BEFORE DELETE ON learning_session_results BEGIN SELECT RAISE(ABORT,'Learning results are immutable'); END;
