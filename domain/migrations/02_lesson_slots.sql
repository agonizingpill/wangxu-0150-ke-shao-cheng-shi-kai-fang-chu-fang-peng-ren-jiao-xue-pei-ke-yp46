-- Current lesson-slot and immutable revision evidence.
CREATE TABLE lesson_slots (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    skill TEXT NOT NULL REFERENCES kitchen_skills(code) CHECK (length(skill) BETWEEN 1 AND 500),
    station TEXT NOT NULL REFERENCES station_blocks(code) CHECK (length(station) BETWEEN 1 AND 500),
    station_kind TEXT NOT NULL CHECK (station_kind IN ('prep-desk', 'plating-desk', 'review-table')),
    starts INTEGER NOT NULL CHECK (starts BETWEEN 0 AND 1000000),
    ends INTEGER NOT NULL CHECK (ends BETWEEN 1 AND 1000000),
    enrolled INTEGER NOT NULL CHECK (enrolled BETWEEN 0 AND 1000),
    limit_n INTEGER NOT NULL CHECK (limit_n BETWEEN 1 AND 1000),
    coach TEXT NOT NULL CHECK (length(coach) BETWEEN 1 AND 500)
);
CREATE INDEX lesson_slots_lookup
    ON lesson_slots (skill, withdrawn, code);
CREATE TABLE lesson_slots_revisions (
    code TEXT NOT NULL
        REFERENCES lesson_slots(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER lesson_slots_revision_increments
BEFORE UPDATE ON lesson_slots
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER lesson_slots_no_restore_on_update
BEFORE UPDATE ON lesson_slots
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
