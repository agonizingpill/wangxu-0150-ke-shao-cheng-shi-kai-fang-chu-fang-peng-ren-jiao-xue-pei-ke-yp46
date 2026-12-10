-- Current learning-path and immutable revision evidence.
CREATE TABLE learning_paths (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    learner TEXT NOT NULL REFERENCES learner_profiles(code) CHECK (length(learner) BETWEEN 1 AND 500),
    goals TEXT NOT NULL CHECK (length(goals) BETWEEN 1 AND 500),
    week TEXT NOT NULL CHECK (length(week) BETWEEN 1 AND 500),
    between_minutes INTEGER NOT NULL CHECK (between_minutes BETWEEN 0 AND 90),
    start_after INTEGER NOT NULL CHECK (start_after BETWEEN 0 AND 1000000),
    must_finish INTEGER NOT NULL CHECK (must_finish BETWEEN 1 AND 1000000),
    advisor TEXT NOT NULL CHECK (length(advisor) BETWEEN 1 AND 500)
);
CREATE INDEX learning_paths_lookup
    ON learning_paths (learner, withdrawn, code);
CREATE TABLE learning_paths_revisions (
    code TEXT NOT NULL
        REFERENCES learning_paths(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER learning_paths_revision_increments
BEFORE UPDATE ON learning_paths
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER learning_paths_no_restore_on_update
BEFORE UPDATE ON learning_paths
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
