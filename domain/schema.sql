-- Current gloss-clip and immutable revision evidence.
CREATE TABLE teaching_clips (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    dialect TEXT NOT NULL CHECK (dialect IN ('north', 'south')),
    gloss TEXT NOT NULL CHECK (length(gloss) BETWEEN 1 AND 500),
    start_ms INTEGER NOT NULL CHECK (start_ms BETWEEN 0 AND 10000000),
    stop_ms INTEGER NOT NULL CHECK (stop_ms BETWEEN 1 AND 10000000),
    allowed INTEGER NOT NULL CHECK (allowed IN (0, 1)),
    asset TEXT NOT NULL CHECK (length(asset) BETWEEN 1 AND 500),
    edition INTEGER NOT NULL CHECK (edition BETWEEN 1 AND 1000)
);
CREATE INDEX teaching_clips_lookup
    ON teaching_clips (dialect, withdrawn, code);
CREATE TABLE teaching_clips_revisions (
    code TEXT NOT NULL
        REFERENCES teaching_clips(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER teaching_clips_revision_increments
BEFORE UPDATE ON teaching_clips
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER teaching_clips_no_restore_on_update
BEFORE UPDATE ON teaching_clips
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
