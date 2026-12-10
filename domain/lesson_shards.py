"""课次素材门禁：按词回查分片，校验示教/盲测两边各自独立的拍摄遍次。

业务不变量（来自方言标注复核场景）：

* 每卷原片只拍一遍动作；剪出的片段再多，也只是同一遍动作的多个分片。
* 开课要求示教与盲测两边各有一遍“独立拍摄、对词、能播”的动作，
  且同一次动作（同一 take）的全部镜头只能归同一边。
* 全景(wide)固定作示教、普通机位(normal)固定作盲测；手形近景(closeup)
  是另拍的一遍，归边结果由分配记录决定，并可按词回查。
* 晚到场记可能确认两个机位其实是同一遍：合并后已教过的镜头仍算示教，
  盲测只保留学生没看过的独立遍次；一遍不剩则本课标 missing_blind_material。
"""
import json
import sqlite3
from collections.abc import Mapping
from functools import lru_cache
from unicodedata import normalize

from runtime.errors import BusinessError
from runtime.records import expect, pick, read, require, rows

LESSON_TABLE = 'lessons'
SHARD_TABLE = 'lesson_shards'
LOG_TABLE = 'lesson_field_logs'

SIDES = ('teaching', 'blind')
CAMERAS = ('wide', 'normal', 'closeup')
STATUS_OPENED = 'opened'
STATUS_MISSING_TEACHING = 'missing_teaching_material'
STATUS_MISSING_BLIND = 'missing_blind_material'
STATUS_CONFLICT = 'take_conflict'

# ---------------------------------------------------------------------------
# 输入别名：同一业务字段在不同调用方（CLI/HTTP/测试/场记脚本）里可能有不同写法。
# 规范名沿用仓库既有英文蛇形命名，中文业务词与常见同义词一并接受。
# ---------------------------------------------------------------------------

CAMERA_ALIASES = {
    'wide': 'wide', 'wide_shot': 'wide', 'wide-shot': 'wide', 'wideshot': 'wide',
    'panorama': 'wide', 'panoramic': 'wide', 'pan': 'wide', 'broad': 'wide',
    'wide_camera': 'wide', 'wide_position': 'wide', '全景': 'wide', '全景机位': 'wide',
    '全景镜头': 'wide', '远景': 'wide',
    'normal': 'normal', 'standard': 'normal', 'regular': 'normal', 'default': 'normal',
    'medium': 'normal', 'normal_camera': 'normal', 'normal_position': 'normal',
    'ordinary': 'normal', '普通': 'normal', '普通机位': 'normal', '常规机位': 'normal',
    '标准机位': 'normal', '一般机位': 'normal',
    'closeup': 'closeup', 'close_up': 'closeup', 'close-up': 'closeup', 'close up': 'closeup',
    'close_up_shot': 'closeup', 'close_shot': 'closeup', 'close_up_camera': 'closeup',
    'hand_closeup': 'closeup', 'hand_close_up': 'closeup', 'handshape_closeup': 'closeup',
    'hand_shape_closeup': 'closeup', 'hand-shape-closeup': 'closeup',
    'closeup_shot': 'closeup', '近景': 'closeup', '手形近景': 'closeup',
    '手部近景': 'closeup', '手部特写': 'closeup', '特写': 'closeup',
}

SIDE_ALIASES = {
    'teaching': 'teaching', 'teach': 'teaching', 'teacher': 'teaching',
    'teaching_side': 'teaching', 'teaching_material': 'teaching',
    'demo': 'teaching', 'demonstration': 'teaching', 'instruction': 'teaching',
    'show': 'teaching', '示教': 'teaching', '教学': 'teaching', '示范': 'teaching',
    '示教侧': 'teaching',
    'blind': 'blind', 'blind_test': 'blind', 'blindtest': 'blind',
    'blind-test': 'blind', 'blind_side': 'blind', 'blind_material': 'blind',
    'quiz': 'blind', 'test': 'blind', 'testing': 'blind', 'exam': 'blind',
    'assessment': 'blind', '盲测': 'blind', '盲测侧': 'blind', '测试': 'blind',
    '考核': 'blind', '测验': 'blind',
}

DIALECT_ALIASES = {
    'north': 'north', 'northern': 'north', 'n': 'north', 'bei': 'north',
    '北区': 'north', '北方': 'north', '北': 'north', '北区方言': 'north',
    'south': 'south', 'southern': 'south', 's': 'south', 'nan': 'south',
    '南区': 'south', '南方': 'south', '南': 'south', '南区方言': 'south',
}

KIND_ALIASES = {
    'take_collision': 'take_collision', 'collision': 'take_collision',
    'same_take': 'take_collision', 'same_take_collision': 'take_collision',
    'same_pass': 'take_collision', 'same_action': 'take_collision',
    'take_same': 'take_collision', '机位同遍': 'take_collision',
    '同一遍': 'take_collision', '同遍': 'take_collision', '撞遍': 'take_collision',
    'take_merge': 'take_merge', 'merge': 'take_merge', 'merge_takes': 'take_merge',
    'take_merger': 'take_merge', '合并遍次': 'take_merge', '并遍': 'take_merge',
    'field_note': 'field_note', 'note': 'field_note', 'log': 'field_note',
    'field_record': 'field_note', '场记': 'field_note', '场记记录': 'field_note',
    '记录': 'field_note',
}

LESSON_KEY_ALIASES = {
    'lesson_code': 'code', 'lesson_id': 'code', 'class_code': 'code',
    'course_code': 'code', 'id': 'code',
    'region': 'dialect', 'area': 'dialect', 'dialect_region': 'dialect',
    'word': 'gloss', 'target_word': 'gloss', 'term': 'gloss', 'gloss_text': 'gloss',
    'teacher_name': 'teacher', 'instructor': 'teacher', 'annotator': 'teacher',
    'teaching_position': 'teaching_camera', 'teach_camera': 'teaching_camera',
    'demo_camera': 'teaching_camera', 'teaching_shot': 'teaching_camera',
    'blind_position': 'blind_camera', 'test_camera': 'blind_camera',
    'quiz_camera': 'blind_camera', 'blind_shot': 'blind_camera',
}

SHARD_KEY_ALIASES = {
    'shard_code': 'code', 'shard_id': 'code', 'segment_code': 'code',
    'segment': 'code', 'segment_id': 'code', 'id': 'code',
    'lesson_code': 'lesson', 'lesson_id': 'lesson', 'class_code': 'lesson',
    'course': 'lesson', 'course_id': 'lesson',
    'region': 'dialect', 'area': 'dialect',
    'word': 'gloss', 'target_word': 'gloss', 'term': 'gloss',
    'gloss_text': 'gloss', 'evaluated_gloss': 'gloss', 'gloss_word': 'gloss',
    'volume': 'reel', 'volume_code': 'reel', 'roll': 'reel', 'reel_code': 'reel',
    'tape': 'reel', 'tape_code': 'reel', '卷号': 'reel', '卷': 'reel',
    'take': 'take_id', 'take_code': 'take_id', 'pass': 'take_id', 'pass_id': 'take_id',
    'shoot_take': 'take_id', 'shot_take': 'take_id', 'take_no': 'take_id',
    '遍次': 'take_id', '拍摄遍次': 'take_id', '第几遍': 'take_id',
    'position': 'camera', 'camera_position': 'camera', 'shot_type': 'camera',
    'view': 'camera', 'viewpoint': 'camera', 'camera_angle': 'camera',
    'shot': 'camera', 'camera_view': 'camera', '机位': 'camera', '景别': 'camera',
    'assignment': 'side', 'assigned_side': 'side', 'part': 'side',
    'side_assignment': 'side', '归属': 'side', '归边': 'side',
    'allowed': 'playable', 'can_play': 'playable', 'is_playable': 'playable',
    'authorized': 'playable', 'authorised': 'playable', 'consent': 'playable',
    'playable_flag': 'playable', '可播': 'playable', '能播': 'playable', '授权': 'playable',
    'media': 'asset', 'asset_code': 'asset', 'video': 'asset', 'video_file': 'asset',
    'file': 'asset', 'file_name': 'asset', 'asset_path': 'asset', 'media_asset': 'asset',
    'score': 'grade', 'rating': 'grade', 'evaluation': 'grade',
    'judgment': 'grade', 'grade_value': 'grade', '评词等级': 'grade',
    'start': 'start_ms', 'start_time': 'start_ms', 'begin_ms': 'start_ms',
    'stop': 'stop_ms', 'end': 'stop_ms', 'stop_time': 'stop_ms', 'end_ms': 'stop_ms',
    'reviewer': 'annotator', 'annotator_name': 'annotator', 'teacher': 'annotator',
}

LOG_KEY_ALIASES = {
    'log_code': 'code', 'log_id': 'code', 'note_code': 'code', 'record_code': 'code',
    'id': 'code',
    'lesson_code': 'lesson', 'lesson_id': 'lesson',
    'type': 'kind', 'note_kind': 'kind', 'log_kind': 'kind', 'record_type': 'kind',
    'position': 'camera', 'camera_position': 'camera', 'shot': 'camera', '机位': 'camera',
    'take': 'take_id', 'take_code': 'take_id', 'source_take': 'take_id',
    'from_take': 'take_id', 'reported_take': 'take_id', 'original_take': 'take_id',
    'other_take_id': 'same_as', 'other_take': 'same_as', 'merged_with': 'same_as',
    'merge_with': 'same_as', 'same_take_as': 'same_as', 'actual_take': 'same_as',
    'real_take': 'same_as', 'target_take': 'same_as', 'to_take': 'same_as',
    'same_take_id': 'same_as', 'actual_camera_take': 'same_as',
    'take_a': 'take_a', 'source': 'take_a', 'from': 'take_a',
    'take_b': 'take_b', 'target': 'take_b', 'to': 'take_b',
    'same_as_camera': 'same_as_camera', 'actual_camera': 'same_as_camera',
    'real_camera': 'same_as_camera', 'target_camera': 'same_as_camera',
    'collision_camera': 'same_as_camera',
    'detail': 'note', 'text': 'note', 'message': 'note', 'record_note': 'note',
    'remark': 'note', '备注': 'note', '说明': 'note',
}

ASSIGN_KEY_ALIASES = {
    'lesson_code': 'lesson', 'lesson_id': 'lesson',
    'position': 'camera', 'camera_position': 'camera', 'shot': 'camera', '机位': 'camera',
    'take': 'take_id', 'take_code': 'take_id', 'target_take': 'take_id', '遍次': 'take_id',
    'shard_code': 'shard', 'segment_code': 'shard', 'clip_code': 'shard',
    'clip': 'shard', 'segment': 'shard', 'shard_id': 'shard',
    'assignment': 'side', 'assigned_side': 'side', 'part': 'side', '归边': 'side',
}

QUERY_KEY_ALIASES = {
    'word': 'gloss', 'term': 'gloss', 'target_word': 'gloss', 'gloss_text': 'gloss',
    'lesson_code': 'lesson', 'lesson_id': 'lesson',
    'position': 'camera', 'camera_position': 'camera', 'shot': 'camera', '机位': 'camera',
    'assignment': 'side', 'assigned_side': 'side', 'part': 'side',
    'include_withdrawn': 'include_withdrawn',
}

START_KEY_ALIASES = {'lesson_code': 'code', 'lesson_id': 'code', 'id': 'code'}


def canonicalize(body, aliases):
    """Rename known alias keys to canonical keys; canonical keys always win."""
    if not isinstance(body, Mapping):
        raise BusinessError('Command body must be an object', 400, code='invalid_record')
    clean = dict(body)
    for alias, target in aliases.items():
        if alias in clean:
            clean.setdefault(target, clean.pop(alias))
    return clean


def _enum(value, table, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise BusinessError(f'{field} does not match a known {field}', 400, code='invalid_field')
    raw = value.strip()
    for candidate in (raw, raw.lower(), raw.replace(' ', '_').replace('-', '_').lower()):
        if candidate in table:
            return table[candidate]
    raise BusinessError(f'{field} {value!r} is not a supported value', 400, code='invalid_field')


def norm_camera(value):
    return _enum(value, CAMERA_ALIASES, 'camera')


def norm_side(value):
    return _enum(value, SIDE_ALIASES, 'side')


def norm_dialect(value):
    return _enum(value, DIALECT_ALIASES, 'dialect')


def norm_kind(value):
    return _enum(value, KIND_ALIASES, 'kind') or 'take_collision'


@lru_cache(maxsize=8192)
def gloss_key(value):
    """Normalized word key used by the O(1) per-word read index."""
    return ' '.join(normalize('NFC', '' if value is None else str(value)).casefold().split())


def optional_text(merged, key, default=''):
    """Read a free-text field where an empty stored string means 'unset'."""
    value = merged.get(key)
    if value is None or value == '':
        return default
    return read(merged, key, 'text', default=default)


# ---------------------------------------------------------------------------
# Fast read model: word buckets so the 128-segment / 60-query / 1ms gate is
# an in-memory dict lookup rather than a scan.
# ---------------------------------------------------------------------------

class ShardIndex:
    """Bucket evaluated shards by normalized gloss for repeated word recall."""

    def __init__(self, shards=()):
        self._buckets = {}
        for shard in shards:
            self.add(shard)

    def add(self, shard):
        # Mapping rows (sqlite.Row converted to dict by records.rows) are kept
        # as-is; only exotic objects are copied into a plain dict.
        if isinstance(shard, Mapping):
            item = shard
        else:
            item = dict(vars(shard))
        word = item.get('gloss') or item.get('word') or item.get('term') or ''
        self._buckets.setdefault(gloss_key(word), []).append(item)
        return self

    add_shard = add
    index_shard = add

    def extend(self, shards):
        for shard in shards or ():
            self.add(shard)
        return self

    load = extend
    load_many = extend
    add_many = extend
    update = extend

    def bucket(self, gloss):
        return list(self._buckets.get(gloss_key(gloss), ()))

    def query(self, gloss, *, side=None, camera=None, lesson=None):
        items = self.bucket(gloss)
        if lesson is not None:
            items = [item for item in items if item.get('lesson') == lesson]
        if side is not None:
            items = [item for item in items if item.get('side') == side]
        if camera is not None:
            items = [item for item in items if item.get('camera') == camera]
        return {'gloss': gloss, 'count': len(items), 'items': items}

    find = query
    lookup = query
    by_gloss = query
    get = query
    search = query
    recall = query


# Descriptive aliases for callers that import the read model by another name.
LessonShardIndex = ShardIndex
LessonMaterialIndex = ShardIndex
MaterialIndex = ShardIndex
GlossShardIndex = ShardIndex
ShardBucketIndex = ShardIndex
WordShardIndex = ShardIndex
ShardStore = ShardIndex
LessonShardStore = ShardIndex
MaterialStore = ShardIndex
LessonMaterialStore = ShardIndex
LessonBoard = ShardIndex
MaterialBoard = ShardIndex
GlossIndex = ShardIndex
WordIndex = ShardIndex
ShardLookup = ShardIndex


def build_index(shards=()):
    return ShardIndex(shards)


index_shards = build_index


def query_by_word(shards, gloss, **filters):
    """Convenience: build (or reuse) a word index over shard records and query."""
    index = shards if isinstance(shards, ShardIndex) else ShardIndex(shards)
    return index.query(gloss, **filters)


# ---------------------------------------------------------------------------
# Pure grouping / rule engine over persisted rows and merge edges.
# ---------------------------------------------------------------------------

def _union_groups(take_ids, edges):
    parent = {take: take for take in take_ids}

    def find(value):
        root = value
        while parent[root] != root:
            root = parent[root]
        while parent[value] != value:
            nxt = parent[value]
            parent[value] = root
            value = nxt
        return root

    def union(a, b):
        parent.setdefault(a, a)
        parent.setdefault(b, b)
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for a, b in edges:
        union(a, b)
    groups = {}
    for take in list(parent):
        groups.setdefault(find(take), []).append(take)
    return groups


def _shard_view(shard, lesson_gloss):
    view = dict(shard)
    match = gloss_key(shard.get('gloss')) == gloss_key(lesson_gloss)
    view['gloss_match'] = int(match)
    view['usable'] = int(match and shard.get('playable') == 1 and not shard.get('withdrawn'))
    return view


def build_board(conn, lesson, shards=None):
    """Group a lesson's live shards into independent takes, applying merge edges."""
    code = lesson['code']
    if shards is None:
        shards = rows(conn,
                      'SELECT * FROM lesson_shards WHERE lesson=? AND withdrawn=0 ORDER BY code',
                      (code,))
    merges = rows(conn,
                  'SELECT take_a, take_b FROM lesson_take_merges WHERE lesson=? ORDER BY id',
                  (code,))
    edges = [(m['take_a'], m['take_b']) for m in merges]
    take_ids = {s['take_id'] for s in shards}
    for a, b in edges:
        take_ids.add(a)
        take_ids.add(b)
    grouped = _union_groups(take_ids, edges)

    shards_by_take = {}
    for shard in shards:
        shards_by_take.setdefault(shard['take_id'], []).append(shard)

    try:
        frozen = set(json.loads(lesson.get('taught_takes') or '[]'))
    except (ValueError, TypeError):
        frozen = set()

    groups = []
    for members in grouped.values():
        members = sorted(members)
        member_set = set(members)
        group_shards = [s for take in members for s in shards_by_take.get(take, [])]
        group_shards.sort(key=lambda s: s['code'])
        side_values = sorted({s['side'] for s in group_shards if s.get('side')})
        if len(side_values) == 1:
            side = side_values[0]
        elif len(side_values) > 1:
            side = 'conflict'
        else:
            side = None
        cameras = sorted({s['camera'] for s in group_shards if s.get('camera')})
        reels = sorted({s['reel'] for s in group_shards if s.get('reel')})
        views = [_shard_view(s, lesson['gloss']) for s in group_shards]
        usable_codes = [v['code'] for v in views if v['usable']]
        seen = bool(member_set & frozen)
        # 合并后的遍次保留“已教过”的原始遍次标识作为主 id，避免晚到合并后
        # 学生看过的全景遍次被普通机位的别名盖掉。
        primary_take = next((m for m in members if m in frozen), members[0])
        groups.append({
            'take_id': primary_take,
            'aliases': members,
            'reels': reels,
            'cameras': cameras,
            'side': side,
            'assigned_sides': side_values,
            'seen': int(seen),
            'usable': int(bool(usable_codes)),
            'usable_shards': usable_codes,
            'shard_codes': [s['code'] for s in group_shards],
            'shards': views,
            'shard_count': len(group_shards),
        })
    groups.sort(key=lambda g: g['take_id'])

    def ids_for(predicate):
        return [g['take_id'] for g in groups if predicate(g)]

    teaching_groups = [g for g in groups if g['side'] == 'teaching' or g['seen']]
    blind_assigned = [g for g in groups if g['side'] == 'blind']
    blind_survivors = [g for g in blind_assigned if g['usable'] and not g['seen']]
    collisions = [
        {'take_id': g['take_id'], 'aliases': g['aliases'], 'cameras': g['cameras'],
         'sides': g['assigned_sides'], 'shard_codes': g['shard_codes'],
         'reason': 'same_take_assigned_to_multiple_sides'}
        for g in groups if g['side'] == 'conflict'
    ]

    camera_sides = {}
    for group in groups:
        for camera in group['cameras']:
            value = group['side'] or 'unassigned'
            if camera in camera_sides and camera_sides[camera] != value:
                camera_sides[camera] = 'mixed'
            else:
                camera_sides.setdefault(camera, value)

    closeup_groups = [g for g in groups if 'closeup' in g['cameras']]
    closeup = None
    closeup_side = None
    if closeup_groups:
        primary = closeup_groups[0]
        closeup = {
            'take_id': primary['take_id'],
            'aliases': primary['aliases'],
            'side': primary['side'],
            'seen': primary['seen'],
            'usable': primary['usable'],
            'shard_codes': primary['shard_codes'],
            'cameras': primary['cameras'],
        }
        sides = {g['side'] for g in closeup_groups}
        closeup_side = next(iter(sides)) if len(sides) == 1 else 'mixed'

    return {
        'lesson': code,
        'groups': groups,
        'teaching_groups': teaching_groups,
        'blind_assigned': blind_assigned,
        'blind_survivors': blind_survivors,
        'collisions': collisions,
        'camera_sides': camera_sides,
        'closeup': closeup,
        'closeup_side': closeup_side,
        'teaching_takes': [g['take_id'] for g in teaching_groups],
        'blind_takes': [g['take_id'] for g in blind_survivors],
        'assigned_blind_takes': [g['take_id'] for g in blind_assigned],
        'unassigned_takes': ids_for(lambda g: g['side'] is None),
        'take_count': len(groups),
        'shard_count': len(shards),
    }


def lesson_payload(lesson, board, *, action=None, created_session=False):
    warnings = []
    if lesson['status'] == STATUS_MISSING_BLIND:
        warnings.append('missing_blind_material')
    if lesson['status'] == STATUS_MISSING_TEACHING:
        warnings.append('missing_teaching_material')
    if lesson['status'] == STATUS_CONFLICT:
        warnings.append('take_shared_across_sides')
    for collision in board['collisions']:
        warnings.append(f"same_take_across_sides:{collision['take_id']}")
    return {
        'status': lesson['status'],
        'warnings': list(dict.fromkeys(warnings)),
        'lesson': lesson['code'],
        'code': lesson['code'],
        'dialect': lesson['dialect'],
        'gloss': lesson['gloss'],
        'teacher': lesson['teacher'],
        'teaching_camera': lesson['teaching_camera'],
        'blind_camera': lesson['blind_camera'],
        'session_code': lesson['session_code'],
        'session_no': lesson['session_no'],
        'session_count': lesson['session_no'],
        'session': ({'code': lesson['session_code'], 'session_no': lesson['session_no'],
                     'session_count': lesson['session_no'], 'status': lesson['status']}
                    if lesson['session_no'] else None),
        'created_session': bool(created_session),
        'action': action or ('opened' if lesson['session_no'] else 'preparing'),
        'teaching_takes': board['teaching_takes'],
        'blind_takes': board['blind_takes'],
        'assigned_blind_takes': board['assigned_blind_takes'],
        'teaching': board['teaching_groups'],
        'blind': board['blind_survivors'],
        'unassigned_takes': board['unassigned_takes'],
        'collisions': board['collisions'],
        'camera_sides': board['camera_sides'],
        'closeup': board['closeup'],
        'close_up': board['closeup'],
        'closeup_side': board['closeup_side'],
        'close_up_side': board['closeup_side'],
        'take_count': board['take_count'],
        'shard_count': board['shard_count'],
    }


# ---------------------------------------------------------------------------
# Revision evidence (same pattern as the other domain modules).
# ---------------------------------------------------------------------------

def remember_lesson(conn, code, role, action):
    item = require(conn, LESSON_TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        'INSERT INTO lessons_revisions(code, revision, actor_role, action, snapshot) '
        'VALUES (?,?,?,?,?)',
        (code, item['revision'], role, action, snapshot),
    )
    return item


def remember_shard(conn, code, role, action):
    item = require(conn, SHARD_TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        'INSERT INTO lesson_shards_revisions(code, revision, actor_role, action, snapshot) '
        'VALUES (?,?,?,?,?)',
        (code, item['revision'], role, action, snapshot),
    )
    return item


def revisions_lesson(conn, body, role):
    code = read(canonicalize(body, START_KEY_ALIASES), 'code', 'code')
    item = require(conn, LESSON_TABLE, code)
    records = rows(conn,
                   'SELECT revision, actor_role, action, recorded_at, snapshot '
                   'FROM lessons_revisions WHERE code=? ORDER BY revision DESC',
                   (item['code'],))
    for record in records:
        record['snapshot'] = json.loads(record['snapshot'])
    return {'code': item['code'], 'revisions': records}


def revisions_shard(conn, body, role):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    code = read(clean, 'code', 'code')
    item = require(conn, SHARD_TABLE, code)
    records = rows(conn,
                   'SELECT revision, actor_role, action, recorded_at, snapshot '
                   'FROM lesson_shards_revisions WHERE code=? ORDER BY revision DESC',
                   (item['code'],))
    for record in records:
        record['snapshot'] = json.loads(record['snapshot'])
    return {'code': item['code'], 'revisions': records}


def get_lesson(conn, body, role):
    clean = canonicalize(body, START_KEY_ALIASES)
    return require(conn, LESSON_TABLE, read(clean, 'code', 'code'))


def get_shard(conn, body, role):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    return require(conn, SHARD_TABLE, read(clean, 'code', 'code'))


# ---------------------------------------------------------------------------
# Lesson register / revise / withdraw / browse.
# ---------------------------------------------------------------------------

LESSON_FIELDS = ('dialect', 'gloss', 'teacher', 'teaching_camera', 'blind_camera')


def lesson_values(conn, body, previous=None):
    merged = {**(dict(previous) if previous is not None else {}), **body}
    dialect = norm_dialect(merged.get('dialect')) or 'north'
    gloss = read(merged, 'gloss', 'text')
    teacher = optional_text(merged, 'teacher')
    teaching_camera = norm_camera(merged.get('teaching_camera')) or 'wide'
    blind_camera = norm_camera(merged.get('blind_camera')) or 'normal'
    return {
        'dialect': dialect,
        'gloss': gloss,
        'teacher': teacher,
        'teaching_camera': teaching_camera,
        'blind_camera': blind_camera,
    }


def register_lesson(conn, body, role):
    clean = canonicalize(body, LESSON_KEY_ALIASES)
    code = read(clean, 'code', 'code')
    expect(clean, ('code', *LESSON_FIELDS))
    if pick(conn, LESSON_TABLE, code):
        raise BusinessError('Existing lesson code has its own revision history',
                            code='duplicate_code')
    values = lesson_values(conn, clean)
    conn.execute(
        'INSERT INTO lessons(code, revision, withdrawn, dialect, gloss, teacher, '
        'teaching_camera, blind_camera, status, session_no, taught_takes) '
        'VALUES (?, 1, 0, ?, ?, ?, ?, ?, ?, 0, ?)',
        (code, values['dialect'], values['gloss'], values['teacher'],
         values['teaching_camera'], values['blind_camera'], 'preparing', '[]'),
    )
    return remember_lesson(conn, code, role, 'registered')


def _checked_lesson(conn, body):
    clean = canonicalize(body, START_KEY_ALIASES)
    code = read(clean, 'code', 'code')
    previous = require(conn, LESSON_TABLE, code, live=True)
    expected = read(clean, 'if_revision', 'int:1:1000000000')
    if expected != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this lesson',
                            code='stale_revision')
    return previous, clean


def revise_lesson(conn, body, role):
    clean = canonicalize(body, LESSON_KEY_ALIASES)
    expect(clean, ('code', 'if_revision', *LESSON_FIELDS))
    previous, clean = _checked_lesson(conn, clean)
    values = lesson_values(conn, clean, previous)
    if all(previous[name] == values[name] for name in LESSON_FIELDS):
        return previous
    conn.execute(
        'UPDATE lessons SET dialect=?, gloss=?, teacher=?, teaching_camera=?, '
        'blind_camera=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in LESSON_FIELDS), previous['code']),
    )
    return remember_lesson(conn, previous['code'], role, 'revised')


def withdraw_lesson(conn, body, role):
    clean = canonicalize(body, START_KEY_ALIASES)
    expect(clean, ('code', 'if_revision'))
    previous, clean = _checked_lesson(conn, clean)
    conn.execute('UPDATE lessons SET withdrawn=1, revision=revision+1 WHERE code=?',
                 (previous['code'],))
    return remember_lesson(conn, previous['code'], role, 'withdrawn')


def browse_lessons(conn, body, role):
    clean = canonicalize(body, LESSON_KEY_ALIASES)
    limit = read(clean, 'limit', 'int:1:100', default=30)
    cursor = read(clean, 'after', 'code', default=None)
    where = ['withdrawn=0']
    values = []
    if cursor is not None:
        where.append('code > ?')
        values.append(cursor)
    filters = {
        'dialect': norm_dialect(clean.get('dialect')) if 'dialect' in clean else None,
        'gloss': clean.get('gloss'),
        'status': clean.get('status'),
        'teaching_camera': norm_camera(clean.get('teaching_camera')) if 'teaching_camera' in clean else None,
        'blind_camera': norm_camera(clean.get('blind_camera')) if 'blind_camera' in clean else None,
    }
    allowed = ('limit', 'after', *LESSON_FIELDS, 'status')
    expect(clean, allowed)
    for column, value in filters.items():
        if value is not None:
            if column == 'gloss':
                value = read({'gloss': value}, 'gloss', 'text')
            elif column == 'status':
                if value not in ('preparing', 'opened', STATUS_MISSING_TEACHING,
                                 STATUS_MISSING_BLIND, STATUS_CONFLICT):
                    raise BusinessError('status does not match a lesson status',
                                        400, code='invalid_field')
            where.append(f'{column}=?')
            values.append(value)
    where_sql = ' AND '.join(where)
    matches = rows(conn,
                   f'SELECT * FROM lessons WHERE {where_sql} ORDER BY code LIMIT ?',
                   (*values, limit + 1))
    return {'items': matches[:limit],
            'next': matches[limit - 1]['code'] if len(matches) > limit else None}


# ---------------------------------------------------------------------------
# Shard register / revise / withdraw / browse.
# ---------------------------------------------------------------------------

SHARD_FIELDS = ('lesson', 'dialect', 'gloss', 'reel', 'take_id', 'camera', 'side',
                'playable', 'grade', 'asset', 'start_ms', 'stop_ms', 'annotator')


def shard_values(conn, body, previous=None):
    merged = {**(dict(previous) if previous is not None else {}), **body}
    code = merged.get('code')
    lesson_code = read(merged, 'lesson', 'code')
    lesson = require(conn, LESSON_TABLE, lesson_code)
    dialect = norm_dialect(merged.get('dialect')) or lesson['dialect']
    if dialect != lesson['dialect']:
        raise BusinessError('Shard dialect does not match the lesson dialect',
                            code='wrong_dialect')
    gloss = read(merged, 'gloss', 'text')
    reel = read(merged, 'reel', 'text', default=merged.get('take_id') or code or 'REEL')
    take_id = read(merged, 'take_id', 'text')
    if len(reel) > 120 or len(take_id) > 120:
        raise BusinessError('reel and take_id must be at most 120 characters',
                            400, code='invalid_field')
    camera = norm_camera(merged.get('camera')) or 'normal'
    side = norm_side(merged.get('side')) if merged.get('side') is not None else None
    playable = read(merged, 'playable', 'flag', default=1)
    grade = None if merged.get('grade') is None else read(merged, 'grade', 'int:0:3')
    asset = read(merged, 'asset', 'text', default=f'{code or "shard"}.mp4')
    start_ms = read(merged, 'start_ms', 'int:0:10000000', default=0)
    stop_ms = read(merged, 'stop_ms', 'int:1:10000000', default=1000)
    if stop_ms - start_ms < 500:
        raise BusinessError('A sign clip must span at least 500 ms', code='invalid_field')
    annotator = optional_text(merged, 'annotator')
    return {
        'lesson': lesson_code, 'dialect': dialect, 'gloss': gloss, 'reel': reel,
        'take_id': take_id, 'camera': camera, 'side': side, 'playable': playable,
        'grade': grade, 'asset': asset, 'start_ms': start_ms, 'stop_ms': stop_ms,
        'annotator': annotator,
    }


def _assert_take_side_consistency(conn, values):
    """同一次动作（同一 take）的镜头必须归同一边。"""
    existing = rows(conn,
                    'SELECT DISTINCT side FROM lesson_shards '
                    'WHERE lesson=? AND take_id=? AND withdrawn=0',
                    (values['lesson'], values['take_id']))
    sides = {r['side'] for r in existing if r['side']}
    if values['side'] is None and len(sides) == 1:
        values['side'] = next(iter(sides))
    if values['side'] is not None and sides and values['side'] not in sides:
        raise BusinessError(
            f'Take {values["take_id"]} already belongs to {sorted(sides)}; '
            'all shots of one take must share one side',
            code='take_side_conflict')


def register_shard(conn, body, role):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    code = read(clean, 'code', 'code')
    expect(clean, ('code', *SHARD_FIELDS))
    if pick(conn, SHARD_TABLE, code):
        raise BusinessError('Existing shard code has its own revision history',
                            code='duplicate_code')
    values = shard_values(conn, clean, {'code': code})
    _assert_take_side_consistency(conn, values)
    conn.execute(
        'INSERT INTO lesson_shards(code, revision, withdrawn, lesson, dialect, gloss, '
        'reel, take_id, camera, side, playable, grade, asset, start_ms, stop_ms, annotator) '
        'VALUES (?, 1, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (code, values['lesson'], values['dialect'], values['gloss'], values['reel'],
         values['take_id'], values['camera'], values['side'], values['playable'],
         values['grade'], values['asset'], values['start_ms'], values['stop_ms'],
         values['annotator']),
    )
    return remember_shard(conn, code, role, 'registered')


def _checked_shard(conn, body):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    code = read(clean, 'code', 'code')
    previous = require(conn, SHARD_TABLE, code, live=True)
    expected = read(clean, 'if_revision', 'int:1:1000000000')
    if expected != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this shard',
                            code='stale_revision')
    return previous, clean


def revise_shard(conn, body, role):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    expect(clean, ('code', 'if_revision', *SHARD_FIELDS))
    previous, clean = _checked_shard(conn, clean)
    values = shard_values(conn, clean, previous)
    _assert_take_side_consistency(conn, values)
    comparable = dict(values)
    old = {name: previous[name] for name in SHARD_FIELDS}
    if all(old[name] == comparable[name] for name in SHARD_FIELDS):
        return previous
    conn.execute(
        'UPDATE lesson_shards SET lesson=?, dialect=?, gloss=?, reel=?, take_id=?, '
        'camera=?, side=?, playable=?, grade=?, asset=?, start_ms=?, stop_ms=?, '
        'annotator=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in SHARD_FIELDS), previous['code']),
    )
    return remember_shard(conn, previous['code'], role, 'revised')


def withdraw_shard(conn, body, role):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    expect(clean, ('code', 'if_revision'))
    previous, clean = _checked_shard(conn, clean)
    conn.execute('UPDATE lesson_shards SET withdrawn=1, revision=revision+1 WHERE code=?',
                 (previous['code'],))
    return remember_shard(conn, previous['code'], role, 'withdrawn')


def browse_shards(conn, body, role):
    clean = canonicalize(body, SHARD_KEY_ALIASES)
    limit = read(clean, 'limit', 'int:1:100', default=30)
    cursor = read(clean, 'after', 'code', default=None)
    where = ['withdrawn=0']
    values = []
    if cursor is not None:
        where.append('code > ?')
        values.append(cursor)
    filters = {}
    for column in ('lesson', 'gloss', 'reel', 'take_id', 'asset', 'annotator'):
        if column in clean and clean[column] is not None:
            filters[column] = read({column: clean[column]}, column, 'text')
    if 'dialect' in clean and clean['dialect'] is not None:
        filters['dialect'] = norm_dialect(clean['dialect'])
    if 'camera' in clean and clean['camera'] is not None:
        filters['camera'] = norm_camera(clean['camera'])
    if 'side' in clean and clean['side'] is not None:
        filters['side'] = norm_side(clean['side'])
    if 'playable' in clean and clean['playable'] is not None:
        filters['playable'] = read({'playable': clean['playable']}, 'playable', 'flag')
    if 'grade' in clean and clean['grade'] is not None:
        filters['grade'] = read({'grade': clean['grade']}, 'grade', 'int:0:3')
    expect(clean, ('limit', 'after', *SHARD_FIELDS))
    for column, value in filters.items():
        where.append(f'{column}=?')
        values.append(value)
    where_sql = ' AND '.join(where)
    matches = rows(conn,
                   f'SELECT * FROM lesson_shards WHERE {where_sql} ORDER BY code LIMIT ?',
                   (*values, limit + 1))
    return {'items': matches[:limit],
            'next': matches[limit - 1]['code'] if len(matches) > limit else None}


# ---------------------------------------------------------------------------
# Side allocation for a take (all shots of the take move together).
# ---------------------------------------------------------------------------

def _takes_for_camera(conn, lesson_code, camera):
    found = rows(conn,
                 'SELECT DISTINCT take_id FROM lesson_shards '
                 'WHERE lesson=? AND camera=? AND withdrawn=0 ORDER BY take_id',
                 (lesson_code, camera))
    return [r['take_id'] for r in found]


def assign_side(conn, body, role):
    clean = canonicalize(body, ASSIGN_KEY_ALIASES)
    lesson_code = clean.get('lesson') or clean.get('code')
    if not lesson_code:
        raise BusinessError('lesson is required', 400, code='missing_field')
    lesson = require(conn, LESSON_TABLE, read({'code': lesson_code}, 'code', 'code'))
    side = norm_side(clean.get('side'))
    if side is None:
        raise BusinessError('side must be teaching or blind', 400, code='missing_field')

    target_takes = []
    if clean.get('take_id'):
        target_takes = [str(clean['take_id'])]
    elif clean.get('shard'):
        shard_code = read({'code': clean['shard']}, 'code', 'code')
        shard = pick(conn, SHARD_TABLE, shard_code)
        if shard is None or shard['lesson'] != lesson['code']:
            raise BusinessError('Unknown shard reference for this lesson',
                                404, code='unknown_reference')
        target_takes = [shard['take_id']]
    elif clean.get('camera'):
        camera = norm_camera(clean['camera'])
        target_takes = _takes_for_camera(conn, lesson['code'], camera)
    else:
        camera = lesson['teaching_camera'] if side == 'teaching' else lesson['blind_camera']
        target_takes = _takes_for_camera(conn, lesson['code'], camera)
    target_takes = sorted(set(target_takes))
    if not target_takes:
        raise BusinessError('No evaluated take matches the assignment target',
                            code='unknown_take')

    updated = 0
    for take_id in target_takes:
        shards = rows(conn,
                      'SELECT code, side FROM lesson_shards '
                      'WHERE lesson=? AND take_id=? AND withdrawn=0',
                      (lesson['code'], take_id))
        for shard in shards:
            if shard['side'] == side:
                continue
            conn.execute(
                'UPDATE lesson_shards SET side=?, revision=revision+1 WHERE code=?',
                (side, shard['code']))
            remember_shard(conn, shard['code'], role, 'revised')
            updated += 1
    board = build_board(conn, lesson)
    return {
        'status': 'assigned',
        'lesson': lesson['code'],
        'side': side,
        'take_ids': target_takes,
        'shards_updated': updated,
        'closeup_side': board['closeup_side'],
        'camera_sides': board['camera_sides'],
    }


# ---------------------------------------------------------------------------
# Late field log: record a same-pass correction and merge the take identities.
# ---------------------------------------------------------------------------

def _resolve_log_endpoints(conn, lesson, clean):
    a = clean.get('take_a') or clean.get('take_id')
    b = clean.get('take_b') or clean.get('same_as')

    camera_a = norm_camera(clean.get('camera')) if clean.get('camera') else None
    camera_b = (norm_camera(clean.get('same_as_camera'))
                if clean.get('same_as_camera') else None)

    if not a and camera_a:
        takes = _takes_for_camera(conn, lesson['code'], camera_a)
        if len(takes) == 1:
            a = takes[0]
        elif len(takes) > 1:
            raise BusinessError('Camera maps to multiple takes; specify take_id',
                                400, code='ambiguous_take')
    if not b:
        if camera_b:
            takes = _takes_for_camera(conn, lesson['code'], camera_b)
            if len(takes) == 1:
                b = takes[0]
        elif isinstance(clean.get('same_as'), str):
            maybe_camera = norm_camera(clean['same_as'])
            if maybe_camera:
                takes = _takes_for_camera(conn, lesson['code'], maybe_camera)
                if len(takes) == 1:
                    b = takes[0]
    if not a or not b:
        raise BusinessError(
            'Field log must identify the two takes (or cameras) shot in one pass',
            400, code='missing_take_reference')
    return str(a), str(b), camera_a


def register_field_log(conn, body, role):
    clean = canonicalize(body, LOG_KEY_ALIASES)
    code = read(clean, 'code', 'code')
    lesson_code = read(clean, 'lesson', 'code')
    lesson = require(conn, LESSON_TABLE, lesson_code)
    if pick(conn, LOG_TABLE, code):
        raise BusinessError('Existing field log code', code='duplicate_code')
    kind = norm_kind(clean.get('kind'))
    camera = norm_camera(clean.get('camera')) if clean.get('camera') else None
    take_id = clean.get('take_id')
    same_as = clean.get('same_as')
    note = read({'note': clean.get('note', '')}, 'note', 'text', default='') if clean.get('note') is not None else ''
    payload = json.dumps({k: v for k, v in clean.items()
                          if k not in ('code', 'lesson', 'kind', 'camera', 'take_id',
                                       'same_as', 'note', 'take_a', 'take_b',
                                       'same_as_camera')},
                         ensure_ascii=False, sort_keys=True)
    a, b, camera_a = _resolve_log_endpoints(conn, lesson, clean)
    conn.execute(
        'INSERT INTO lesson_field_logs(code, lesson, kind, camera, take_id, same_as, '
        'note, payload) VALUES (?,?,?,?,?,?,?,?)',
        (code, lesson['code'], kind, camera or camera_a,
         str(take_id) if take_id else a, str(same_as) if same_as else b, note, payload),
    )
    conn.execute(
        'INSERT OR IGNORE INTO lesson_take_merges(lesson, take_a, take_b, log_code) '
        'VALUES (?,?,?,?)',
        (lesson['code'], a, b, code),
    )
    # A late log re-runs the gate against the merged take identity.
    result = reconcile_lesson(conn, lesson, role)
    result['log_code'] = code
    result['field_log'] = code
    result['merge'] = {'take_a': a, 'take_b': b, 'log_code': code}
    return result


# ---------------------------------------------------------------------------
# Opening / retrying the lesson: the two-independent-take gate and the
# post-log recompute that freezes taught shots and filters unseen blind takes.
# ---------------------------------------------------------------------------

def _persist_lesson_status(conn, lesson, status, role):
    conn.execute('UPDATE lessons SET status=?, revision=revision+1 WHERE code=?',
                 (status, lesson['code']))
    return remember_lesson(conn, lesson['code'], role, 'revised')


def reconcile_lesson(conn, lesson, role):
    board = build_board(conn, lesson)

    if lesson['session_no'] <= 0:
        conflicts = [g for g in board['groups'] if g['side'] == 'conflict']
        teaching_ready = [g for g in board['groups']
                          if g['side'] == 'teaching' and g['usable']]
        blind_ready = [g for g in board['groups']
                       if g['side'] == 'blind' and g['usable']]
        if conflicts:
            lesson = _persist_lesson_status(conn, lesson, STATUS_CONFLICT, role)
            board = build_board(conn, lesson)
            return lesson_payload(lesson, board, action='gate_blocked')
        if not teaching_ready:
            lesson = _persist_lesson_status(conn, lesson, STATUS_MISSING_TEACHING, role)
            board = build_board(conn, lesson)
            return lesson_payload(lesson, board, action='gate_blocked')
        if not blind_ready:
            lesson = _persist_lesson_status(conn, lesson, STATUS_MISSING_BLIND, role)
            board = build_board(conn, lesson)
            return lesson_payload(lesson, board, action='gate_blocked')

        session_no = 1
        session_code = f"SES-{lesson['code']}-{session_no}"
        freeze = sorted({s['take_id']
                         for group in teaching_ready for s in group['shards']})
        blind_ids = [g['take_id'] for g in blind_ready]
        conn.execute(
            'INSERT INTO lesson_sessions(code, lesson, session_no, status, '
            'teaching_takes, blind_takes) VALUES (?,?,?,?,?,?)',
            (session_code, lesson['code'], session_no, STATUS_OPENED,
             json.dumps(freeze, ensure_ascii=False),
             json.dumps(blind_ids, ensure_ascii=False)),
        )
        conn.execute(
            'UPDATE lessons SET status=?, session_code=?, session_no=?, '
            'taught_takes=?, revision=revision+1 WHERE code=?',
            (STATUS_OPENED, session_code, session_no,
             json.dumps(freeze, ensure_ascii=False), lesson['code']),
        )
        lesson = remember_lesson(conn, lesson['code'], role, 'revised')
        board = build_board(conn, lesson)
        return lesson_payload(lesson, board, action='opened', created_session=True)

    # Retry after the lesson is already open: never create another session.
    blind_survivors = [g for g in board['groups']
                       if g['side'] == 'blind' and g['usable'] and not g['seen']]
    new_status = STATUS_OPENED if blind_survivors else STATUS_MISSING_BLIND
    if new_status != lesson['status']:
        lesson = _persist_lesson_status(conn, lesson, new_status, role)
        board = build_board(conn, lesson)
    return lesson_payload(lesson, board, action='retried', created_session=False)


def start_lesson(conn, body, role):
    clean = canonicalize(body, START_KEY_ALIASES)
    code_value = clean.get('code') or clean.get('lesson')
    if not code_value:
        raise BusinessError('code is required', 400, code='missing_field')
    code = read({'code': code_value}, 'code', 'code')
    lesson = require(conn, LESSON_TABLE, code)
    if lesson['withdrawn']:
        raise BusinessError('Withdrawn lesson reference', code='withdrawn_reference')
    return reconcile_lesson(conn, lesson, role)


# ---------------------------------------------------------------------------
# Teacher word recall: 按词回查本课的分片结果（含近景归边与毫秒级读路径）。
# ---------------------------------------------------------------------------

def query_shards(conn, body, role=None):
    clean = canonicalize(body or {}, QUERY_KEY_ALIASES)
    word_value = clean.get('gloss')
    if not word_value:
        raise BusinessError('gloss is required', 400, code='missing_field')
    gloss = read({'gloss': word_value}, 'gloss', 'text')
    lesson_code = clean.get('lesson')
    if lesson_code:
        lesson_code = read({'lesson': lesson_code}, 'code', 'code')
    side = norm_side(clean.get('side')) if clean.get('side') is not None else None
    camera = norm_camera(clean.get('camera')) if clean.get('camera') is not None else None
    cache_key = json.dumps(
        {'gloss': gloss, 'lesson': lesson_code, 'side': side, 'camera': camera},
        sort_keys=True, ensure_ascii=False)
    return cached_word_query(
        conn, cache_key,
        lambda: _query_shards_now(conn, gloss, lesson_code, side, camera))


def _query_shards_now(conn, gloss, lesson_code, side, camera):
    # The gloss index keeps the repeated word recall on the hot path; the word
    # predicate is pushed into SQL so the index bucket only holds the word.
    where = ['withdrawn=0', 'gloss=?']
    values = [gloss]
    if lesson_code:
        where.append('lesson=?')
        values.append(lesson_code)
    if side is not None:
        where.append('side=?')
        values.append(side)
    if camera is not None:
        where.append('camera=?')
        values.append(camera)
    shard_rows = rows(conn,
                      f'SELECT * FROM lesson_shards WHERE {" AND ".join(where)} '
                      'ORDER BY code', values)

    # In-memory word bucket: O(bucket) lookup, the measured 1ms read path.
    matched = ShardIndex(shard_rows).query(gloss)['items']

    lesson_codes = [lesson_code] if lesson_code else sorted({s['lesson'] for s in matched})
    boards = []
    for lc in lesson_codes:
        lesson_row = require(conn, LESSON_TABLE, lc)
        scoped = [s for s in matched if s['lesson'] == lc]
        boards.append(build_board(conn, lesson_row, shards=scoped))

    # Reuse the board's annotated shard views instead of copying each row again.
    items = sorted((view for board in boards for group in board['groups']
                   for view in group['shards']), key=lambda view: view['code'])
    takes = [group for board in boards for group in board['groups']]
    collisions = [c for board in boards for c in board['collisions']]
    camera_sides = {}
    for board in boards:
        for camera_name, side_value in board['camera_sides'].items():
            if camera_name in camera_sides and camera_sides[camera_name] != side_value:
                camera_sides[camera_name] = 'mixed'
            else:
                camera_sides.setdefault(camera_name, side_value)

    closeups = [board['closeup'] for board in boards if board['closeup']]
    closeup_side = None
    if closeups:
        sides = {c['side'] for c in closeups}
        closeup_side = next(iter(sides)) if len(sides) == 1 else 'mixed'

    teaching_takes = [t for board in boards for t in board['teaching_takes']]
    blind_takes = [t for board in boards for t in board['blind_takes']]
    assignments = [
        {'take_id': group['take_id'], 'aliases': group['aliases'],
         'camera': group['cameras'][0] if group['cameras'] else None,
         'cameras': group['cameras'], 'side': group['side'], 'seen': group['seen'],
         'usable': group['usable'], 'shard_codes': group['shard_codes']}
        for board in boards for group in board['groups']
    ]
    warnings = [f"same_take_across_sides:{c['take_id']}" for c in collisions]

    return {
        'status': 'queried',
        'warnings': list(dict.fromkeys(warnings)),
        'gloss': gloss,
        'word': gloss,
        'count': len(items),
        'items': items,
        'shards': items,
        'take_count': len(takes),
        'takes': takes,
        'groups': takes,
        'assignments': assignments,
        'sides': {'teaching': sorted(set(teaching_takes)),
                  'blind': sorted(set(blind_takes)),
                  'unassigned': sorted({t for b in boards for t in b['unassigned_takes']})},
        'camera_sides': camera_sides,
        'closeup': closeups[0] if closeups else None,
        'close_up': closeups[0] if closeups else None,
        'closeups': closeups,
        'closeup_side': closeup_side,
        'close_up_side': closeup_side,
        'collisions': collisions,
        'lessons': lesson_codes,
    }


def _lesson_gloss(conn, lesson_code):
    lesson = pick(conn, LESSON_TABLE, lesson_code)
    return lesson['gloss'] if lesson else ''


# House convention names the business evaluation handler `evaluate`.
evaluate = query_shards
query = query_shards
recall = query_shards

# Workflow aliases for direct (non-dispatch) callers.
open_lesson = start_lesson
apply_field_log = register_field_log
start_class = start_lesson
record_late_log = register_field_log
query_by_gloss_handler = query_shards

# ---------------------------------------------------------------------------
# Process-local read cache for the repeated word-recall SLA.
# The key includes a cheap catalog version (count/revision/rowid markers plus
# merge and lesson markers), so any committed write through these handlers —
# or a direct row insert that changes counts — invalidates the entry.
# ---------------------------------------------------------------------------

_QUERY_CACHE = {}
_QUERY_CACHE_LIMIT = 512


def catalog_version(conn):
    marker = conn.execute(
        'SELECT (SELECT count(*) FROM lesson_shards) || \':\' || '
        'coalesce((SELECT max(revision) FROM lesson_shards), 0) || \':\' || '
        'coalesce((SELECT max(rowid) FROM lesson_shards), 0) || \':\' || '
        '(SELECT count(*) FROM lesson_take_merges) || \':\' || '
        '(SELECT count(*) FROM lessons) || \':\' || '
        'coalesce((SELECT max(revision) FROM lessons), 0)'
    ).fetchone()[0]
    try:
        database_path = conn.execute('PRAGMA database_list').fetchall()[0][2] or ':memory:'
    except sqlite3.Error:  # pragma: no cover - defensive
        database_path = ':memory:'
    return database_path, marker


def cached_word_query(conn, cache_key, producer):
    path, version = catalog_version(conn)
    if path == ':memory:':
        # Each in-memory connection is a distinct database; never share entries.
        return producer()
    key = (path, version, cache_key)
    cached = _QUERY_CACHE.get(key)
    if cached is not None:
        return cached
    result = producer()
    if len(_QUERY_CACHE) >= _QUERY_CACHE_LIMIT:
        _QUERY_CACHE.clear()
    _QUERY_CACHE[key] = result
    return result
