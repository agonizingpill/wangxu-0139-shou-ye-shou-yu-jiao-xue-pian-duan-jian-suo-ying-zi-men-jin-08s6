-- Current release-gate and immutable revision evidence.
CREATE TABLE candidate_gates (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    revision_tag TEXT NOT NULL CHECK (length(revision_tag) BETWEEN 1 AND 500),
    oldest_sample INTEGER NOT NULL CHECK (oldest_sample BETWEEN 0 AND 10000000),
    minimum_each INTEGER NOT NULL CHECK (minimum_each BETWEEN 1 AND 1000),
    max_drop REAL NOT NULL CHECK (max_drop BETWEEN 0 AND 1),
    preferred TEXT NOT NULL CHECK (preferred IN ('baseline', 'candidate')),
    release_group TEXT NOT NULL CHECK (length(release_group) BETWEEN 1 AND 500)
);
CREATE INDEX candidate_gates_lookup
    ON candidate_gates (revision_tag, withdrawn, code);
CREATE TABLE candidate_gates_revisions (
    code TEXT NOT NULL
        REFERENCES candidate_gates(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER candidate_gates_revision_increments
BEFORE UPDATE ON candidate_gates
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER candidate_gates_no_restore_on_update
BEFORE UPDATE ON candidate_gates
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
