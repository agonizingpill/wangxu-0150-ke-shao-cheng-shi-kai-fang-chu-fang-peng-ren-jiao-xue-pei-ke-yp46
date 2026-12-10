-- Current kitchen-learner and immutable revision evidence.
CREATE TABLE learner_profiles (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    done TEXT NOT NULL CHECK (length(done) BETWEEN 1 AND 500),
    preferred TEXT NOT NULL CHECK (length(preferred) BETWEEN 1 AND 500),
    available_from INTEGER NOT NULL CHECK (available_from BETWEEN 0 AND 1000000),
    available_until INTEGER NOT NULL CHECK (available_until BETWEEN 1 AND 1000000),
    effort_limit INTEGER NOT NULL CHECK (effort_limit BETWEEN 1 AND 40),
    max_units INTEGER NOT NULL CHECK (max_units BETWEEN 1 AND 6),
    allows_practice INTEGER NOT NULL CHECK (allows_practice IN (0, 1))
);
CREATE INDEX learner_profiles_lookup
    ON learner_profiles (done, withdrawn, code);
CREATE TABLE learner_profiles_revisions (
    code TEXT NOT NULL
        REFERENCES learner_profiles(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER learner_profiles_revision_increments
BEFORE UPDATE ON learner_profiles
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER learner_profiles_no_restore_on_update
BEFORE UPDATE ON learner_profiles
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
