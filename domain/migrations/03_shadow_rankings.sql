-- Current shadow-request and immutable revision evidence.
CREATE TABLE shadow_rankings (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    query TEXT NOT NULL REFERENCES gloss_queries(code) CHECK (length(query) BETWEEN 1 AND 500),
    revision_tag TEXT NOT NULL CHECK (length(revision_tag) BETWEEN 1 AND 500),
    candidate TEXT NOT NULL CHECK (length(candidate) BETWEEN 1 AND 500),
    baseline TEXT NOT NULL CHECK (length(baseline) BETWEEN 1 AND 500),
    arrival INTEGER NOT NULL CHECK (arrival BETWEEN 0 AND 10000000),
    query_seen INTEGER NOT NULL CHECK (query_seen BETWEEN 1 AND 1000000)
);
CREATE INDEX shadow_rankings_lookup
    ON shadow_rankings (query, withdrawn, code);
CREATE TABLE shadow_rankings_revisions (
    code TEXT NOT NULL
        REFERENCES shadow_rankings(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER shadow_rankings_revision_increments
BEFORE UPDATE ON shadow_rankings
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER shadow_rankings_no_restore_on_update
BEFORE UPDATE ON shadow_rankings
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
