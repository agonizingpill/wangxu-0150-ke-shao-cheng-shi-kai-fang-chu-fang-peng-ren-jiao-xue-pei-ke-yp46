-- Current station-block and immutable revision evidence.
CREATE TABLE station_blocks (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    kind TEXT NOT NULL CHECK (kind IN ('prep-desk', 'plating-desk', 'review-table')),
    opens INTEGER NOT NULL CHECK (opens BETWEEN 0 AND 1000000),
    closes INTEGER NOT NULL CHECK (closes BETWEEN 1 AND 1000000),
    capacity INTEGER NOT NULL CHECK (capacity BETWEEN 1 AND 1000),
    held INTEGER NOT NULL CHECK (held BETWEEN 0 AND 1000),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    zone TEXT NOT NULL CHECK (length(zone) BETWEEN 1 AND 500)
);
CREATE INDEX station_blocks_lookup
    ON station_blocks (kind, withdrawn, code);
CREATE TABLE station_blocks_revisions (
    code TEXT NOT NULL
        REFERENCES station_blocks(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER station_blocks_revision_increments
BEFORE UPDATE ON station_blocks
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER station_blocks_no_restore_on_update
BEFORE UPDATE ON station_blocks
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
