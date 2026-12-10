-- 课次素材门禁：课程、已评分片、课次台账、晚到场记与同遍合并证据。
-- 规则：完整性按“独立拍摄遍次”计数，不按片段条数；同一次动作的镜头归同一边。

CREATE TABLE lessons (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    dialect TEXT NOT NULL CHECK (dialect IN ('north', 'south')),
    gloss TEXT NOT NULL CHECK (length(gloss) BETWEEN 1 AND 500),
    teacher TEXT NOT NULL DEFAULT ''
        CHECK (length(teacher) <= 500),
    teaching_camera TEXT NOT NULL DEFAULT 'wide'
        CHECK (teaching_camera IN ('wide', 'normal', 'closeup')),
    blind_camera TEXT NOT NULL DEFAULT 'normal'
        CHECK (blind_camera IN ('wide', 'normal', 'closeup')),
    status TEXT NOT NULL DEFAULT 'preparing'
        CHECK (status IN ('preparing', 'opened', 'missing_teaching_material',
                         'missing_blind_material', 'take_conflict')),
    session_code TEXT,
    session_no INTEGER NOT NULL DEFAULT 0
        CHECK (session_no >= 0),
    taught_takes TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX lessons_lookup ON lessons (dialect, withdrawn, code);

CREATE TABLE lessons_revisions (
    code TEXT NOT NULL
        REFERENCES lessons(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin', 'operator', 'viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER lessons_revision_increments
BEFORE UPDATE ON lessons
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER lessons_no_restore_on_update
BEFORE UPDATE ON lessons
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;

-- 老师已评过词的剪出片段（分片/已评素材）。take_id 标识“同一次动作的一遍”，
-- reel 标识原片卷；同一 take_id 下可以有任意多段分片，但只算一遍动作。
CREATE TABLE lesson_shards (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    lesson TEXT NOT NULL REFERENCES lessons(code)
        CHECK (length(lesson) BETWEEN 1 AND 60),
    dialect TEXT NOT NULL CHECK (dialect IN ('north', 'south')),
    gloss TEXT NOT NULL CHECK (length(gloss) BETWEEN 1 AND 500),
    reel TEXT NOT NULL CHECK (length(reel) BETWEEN 1 AND 120),
    take_id TEXT NOT NULL CHECK (length(take_id) BETWEEN 1 AND 120),
    camera TEXT NOT NULL DEFAULT 'normal'
        CHECK (camera IN ('wide', 'normal', 'closeup')),
    side TEXT CHECK (side IS NULL OR side IN ('teaching', 'blind')),
    playable INTEGER NOT NULL DEFAULT 1
        CHECK (playable IN (0, 1)),
    grade INTEGER CHECK (grade IS NULL OR grade BETWEEN 0 AND 3),
    asset TEXT NOT NULL CHECK (length(asset) BETWEEN 1 AND 500),
    start_ms INTEGER NOT NULL DEFAULT 0
        CHECK (start_ms BETWEEN 0 AND 10000000),
    stop_ms INTEGER NOT NULL DEFAULT 1000
        CHECK (stop_ms BETWEEN 1 AND 10000000),
    annotator TEXT NOT NULL DEFAULT ''
        CHECK (length(annotator) <= 500)
);
CREATE INDEX lesson_shards_gloss
    ON lesson_shards (gloss, withdrawn, code);
CREATE INDEX lesson_shards_lesson_take
    ON lesson_shards (lesson, withdrawn, take_id);
CREATE INDEX lesson_shards_camera
    ON lesson_shards (lesson, camera, side);

CREATE TABLE lesson_shards_revisions (
    code TEXT NOT NULL
        REFERENCES lesson_shards(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin', 'operator', 'viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER lesson_shards_revision_increments
BEFORE UPDATE ON lesson_shards
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER lesson_shards_no_restore_on_update
BEFORE UPDATE ON lesson_shards
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;

-- 课次台账：一课只允许一个课次；重试开课复用同一行，不新增课次。
CREATE TABLE lesson_sessions (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 80),
    lesson TEXT NOT NULL REFERENCES lessons(code),
    session_no INTEGER NOT NULL CHECK (session_no >= 1),
    status TEXT NOT NULL DEFAULT 'opened'
        CHECK (status IN ('opened', 'missing_blind_material')),
    teaching_takes TEXT NOT NULL DEFAULT '[]',
    blind_takes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (lesson, session_no)
);

-- 晚到的场记记录（例如补报两个机位其实拍的是同一遍）。
CREATE TABLE lesson_field_logs (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    lesson TEXT NOT NULL REFERENCES lessons(code),
    kind TEXT NOT NULL DEFAULT 'take_collision'
        CHECK (kind IN ('take_collision', 'take_merge', 'field_note')),
    camera TEXT CHECK (camera IS NULL OR camera IN ('wide', 'normal', 'closeup')),
    take_id TEXT,
    same_as TEXT,
    note TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX lesson_field_logs_lesson
    ON lesson_field_logs (lesson, recorded_at, code);

-- 场记确认的“同遍”合并边；查询时用并查集把两边的镜头并回同一遍。
CREATE TABLE lesson_take_merges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lesson TEXT NOT NULL REFERENCES lessons(code),
    take_a TEXT NOT NULL CHECK (length(take_a) BETWEEN 1 AND 120),
    take_b TEXT NOT NULL CHECK (length(take_b) BETWEEN 1 AND 120),
    log_code TEXT NOT NULL REFERENCES lesson_field_logs(code),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (lesson, take_a, take_b)
);
CREATE INDEX lesson_take_merges_lesson
    ON lesson_take_merges (lesson);
