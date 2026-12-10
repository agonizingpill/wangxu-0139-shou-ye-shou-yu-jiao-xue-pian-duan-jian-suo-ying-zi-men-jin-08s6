"""只显示仍授权的区间定位；方言范围不符合时仍保留解释。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('dialect', 'gloss', 'start_ms', 'stop_ms', 'allowed', 'asset', 'edition')
TABLE = 'teaching_clips'


def values_for(conn, body):
    values = {
        'dialect': read(body, 'dialect', 'choice:north:south'),
        'gloss': read(body, 'gloss', 'text'),
        'start_ms': read(body, 'start_ms', 'int:0:10000000'),
        'stop_ms': read(body, 'stop_ms', 'int:1:10000000'),
        'allowed': read(body, 'allowed', 'flag'),
        'asset': read(body, 'asset', 'code'),
        'edition': read(body, 'edition', 'int:1:1000'),
    }
    if values['stop_ms']-values['start_ms'] < 500:
        raise BusinessError('A sign clip must span at least 500 ms')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM teaching_clips_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO teaching_clips_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
        (code, item['revision'], role, action, snapshot),
    )
    return item


def register(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', *FIELDS))
    if pick(conn, TABLE, code):
        raise BusinessError('Existing code has its own revision history', code='duplicate_code')
    values = values_for(conn, body)
    conn.execute(
        'INSERT INTO teaching_clips(code, dialect, gloss, start_ms, stop_ms, allowed, asset, edition) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (code, *(values[name] for name in FIELDS)),
    )
    return remember(conn, code, role, 'registered')


def checked_revision(conn, body):
    code = read(body, 'code', 'code')
    previous = require(conn, TABLE, code, live=True)
    expected = read(body, 'if_revision', 'int:1:1000000000')
    if expected != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    return previous


def revise(conn, body, role):
    expect(body, ('code', 'if_revision', *FIELDS))
    previous = checked_revision(conn, body)
    values = values_for(conn, {**previous, **body})
    if all(previous[name] == values[name] for name in FIELDS):
        return previous
    conn.execute(
        'UPDATE teaching_clips SET dialect=?, gloss=?, start_ms=?, stop_ms=?, allowed=?, asset=?, edition=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE teaching_clips SET withdrawn=1, revision=revision+1 WHERE code=?',
        (previous['code'],),
    )
    return remember(conn, previous['code'], role, 'withdrawn')


def browse(conn, body, role):
    limit = read(body, 'limit', 'int:1:100', default=30)
    cursor = read(body, 'after', 'code', default=None)
    where = ['withdrawn=0']
    values = []
    if cursor is not None:
        where.append('code > ?')
        values.append(cursor)
    for column in FIELDS:
        if column in body:
            where.append(column + '=?')
            values.append(values_for_filter(column, body))
    expect(body, ('limit', 'after', *FIELDS))
    where_sql = ' AND '.join(where)
    matches = rows(conn, f'SELECT * FROM teaching_clips WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'dialect': 'choice:north:south', 'gloss': 'text', 'start_ms': 'int:0:10000000', 'stop_ms': 'int:1:10000000', 'allowed': 'flag', 'asset': 'code', 'edition': 'int:1:1000'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    dialect = read(body,'dialect','choice:north:south')
    clip = pick(conn,TABLE,read(body,'code','code'))
    if not clip or clip['withdrawn'] or not clip['allowed'] or clip['dialect']!=dialect:
        return {'status':'hidden','asset':None}
    return {'status':'playable','asset':clip['asset'],'span':[clip['start_ms'],clip['stop_ms']],
            'clip_revision':clip['revision'],'edition':clip['edition']}
