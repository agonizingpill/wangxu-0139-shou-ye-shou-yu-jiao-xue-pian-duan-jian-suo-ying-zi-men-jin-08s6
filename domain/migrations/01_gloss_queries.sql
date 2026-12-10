-- Current gloss-query and immutable revision evidence.
CREATE TABLE gloss_queries (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    dialect TEXT NOT NULL CHECK (dialect IN ('north', 'south')),
    utterance TEXT NOT NULL CHECK (length(utterance) BETWEEN 1 AND 500),
    normalize_mode TEXT NOT NULL CHECK (normalize_mode IN ('nfc', 'nfkc')),
    instruction TEXT NOT NULL CHECK (length(instruction) BETWEEN 1 AND 500),
    sample_count INTEGER NOT NULL CHECK (sample_count BETWEEN 1 AND 10000),
    release_channel TEXT NOT NULL CHECK (length(release_channel) BETWEEN 1 AND 500)
);
CREATE INDEX gloss_queries_lookup
    ON gloss_queries (dialect, withdrawn, code);
CREATE TABLE gloss_queries_revisions (
    code TEXT NOT NULL
        REFERENCES gloss_queries(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER gloss_queries_revision_increments
BEFORE UPDATE ON gloss_queries
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER gloss_queries_no_restore_on_update
BEFORE UPDATE ON gloss_queries
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
