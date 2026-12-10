-- Current gloss-label and immutable revision evidence.
CREATE TABLE gloss_judgments (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    query TEXT NOT NULL REFERENCES gloss_queries(code) CHECK (length(query) BETWEEN 1 AND 500),
    clip TEXT NOT NULL REFERENCES teaching_clips(code) CHECK (length(clip) BETWEEN 1 AND 500),
    grade INTEGER NOT NULL CHECK (grade BETWEEN 0 AND 3),
    clip_seen INTEGER NOT NULL CHECK (clip_seen BETWEEN 1 AND 1000000),
    query_seen INTEGER NOT NULL CHECK (query_seen BETWEEN 1 AND 1000000),
    annotator TEXT NOT NULL CHECK (length(annotator) BETWEEN 1 AND 500)
);
CREATE INDEX gloss_judgments_lookup
    ON gloss_judgments (query, withdrawn, code);
CREATE TABLE gloss_judgments_revisions (
    code TEXT NOT NULL
        REFERENCES gloss_judgments(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER gloss_judgments_revision_increments
BEFORE UPDATE ON gloss_judgments
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER gloss_judgments_no_restore_on_update
BEFORE UPDATE ON gloss_judgments
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
