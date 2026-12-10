-- Current kitchen-skill and immutable revision evidence.
CREATE TABLE kitchen_skills (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    category TEXT NOT NULL CHECK (category IN ('preparation', 'presentation', 'coordination')),
    label TEXT NOT NULL CHECK (length(label) BETWEEN 1 AND 500),
    requires TEXT NOT NULL CHECK (length(requires) BETWEEN 1 AND 500),
    effort INTEGER NOT NULL CHECK (effort BETWEEN 1 AND 10),
    classroom TEXT NOT NULL CHECK (classroom IN ('practice', 'discussion')),
    valid_group TEXT NOT NULL CHECK (length(valid_group) BETWEEN 1 AND 500)
);
CREATE INDEX kitchen_skills_lookup
    ON kitchen_skills (category, withdrawn, code);
CREATE TABLE kitchen_skills_revisions (
    code TEXT NOT NULL
        REFERENCES kitchen_skills(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER kitchen_skills_revision_increments
BEFORE UPDATE ON kitchen_skills
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER kitchen_skills_no_restore_on_update
BEFORE UPDATE ON kitchen_skills
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
