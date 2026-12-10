"""从方言课上归档词查询提取词项、覆盖标注工位。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('dialect', 'utterance', 'normalize_mode', 'instruction', 'sample_count', 'release_channel')
TABLE = 'gloss_queries'


def values_for(conn, body):
    values = {
        'dialect': read(body, 'dialect', 'choice:north:south'),
        'utterance': read(body, 'utterance', 'text'),
        'normalize_mode': read(body, 'normalize_mode', 'choice:nfc:nfkc'),
        'instruction': read(body, 'instruction', 'text'),
        'sample_count': read(body, 'sample_count', 'int:1:10000'),
        'release_channel': read(body, 'release_channel', 'code'),
    }

    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM gloss_queries_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO gloss_queries_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO gloss_queries(code, dialect, utterance, normalize_mode, instruction, sample_count, release_channel) VALUES (?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE gloss_queries SET dialect=?, utterance=?, normalize_mode=?, instruction=?, sample_count=?, release_channel=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE gloss_queries SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM gloss_queries WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'dialect': 'choice:north:south', 'utterance': 'text', 'normalize_mode': 'choice:nfc:nfkc', 'instruction': 'text', 'sample_count': 'int:1:10000', 'release_channel': 'code'}
    return read(body, column, policies[column])


from unicodedata import normalize


def evaluate(conn, body, role):
    query = require(conn,TABLE,read(body,'code','code'),live=True)
    user_input = read(body,'utterance',default=query['utterance'])
    normalized = normalize(query['normalize_mode'].upper(),user_input).casefold()
    tokens = sorted(terms(normalized))
    if not tokens:
        return {'status':'manual_gloss','terms':[]}
    return {'status':'tokenized','terms':tokens,'dialect':query['dialect'],'min_labels':query['sample_count'],
            'query_revision':query['revision'],'channel':query['release_channel']}
