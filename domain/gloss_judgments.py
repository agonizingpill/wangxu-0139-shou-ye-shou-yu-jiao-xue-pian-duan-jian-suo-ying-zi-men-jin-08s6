"""只由当前版次且授权的教材参与评测理想序列。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('query', 'clip', 'grade', 'clip_seen', 'query_seen', 'annotator')
TABLE = 'gloss_judgments'


def values_for(conn, body):
    values = {
        'query': read(body, 'query', 'code'),
        'clip': read(body, 'clip', 'code'),
        'grade': read(body, 'grade', 'int:0:3'),
        'clip_seen': read(body, 'clip_seen', 'int:1:1000000'),
        'query_seen': read(body, 'query_seen', 'int:1:1000000'),
        'annotator': read(body, 'annotator', 'text'),
    }
    require(conn, 'gloss_queries', values['query'], live=True)
    require(conn, 'teaching_clips', values['clip'], live=True)
    query = require(conn,'gloss_queries',values['query'])
    clip = require(conn,'teaching_clips',values['clip'])
    if query['dialect'] != clip['dialect']:
        raise BusinessError('Label outside approved dialect', code='wrong_dialect')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM gloss_judgments_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO gloss_judgments_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO gloss_judgments(code, query, clip, grade, clip_seen, query_seen, annotator) VALUES (?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE gloss_judgments SET query=?, clip=?, grade=?, clip_seen=?, query_seen=?, annotator=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE gloss_judgments SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM gloss_judgments WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'query': 'code', 'clip': 'code', 'grade': 'int:0:3', 'clip_seen': 'int:1:1000000', 'query_seen': 'int:1:1000000', 'annotator': 'text'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    from domain.teaching_clips import evaluate as playable
    code = read(body,'query','code')
    query = require(conn,'gloss_queries',code,live=True)
    labels, excluded = {}, []
    for label in rows(conn,'SELECT * FROM gloss_judgments WHERE query=? AND withdrawn=0 ORDER BY code',(code,)):
        live = playable(conn,{'code':label['clip'],'dialect':query['dialect']},role)
        if live['status']!='playable' or (label['query_seen'],label['clip_seen'])!=(query['revision'],live['clip_revision']):
            excluded.append(label['code'])
            continue
        labels[label['clip']] = max(labels.get(label['clip'],0),label['grade'])
    return {'status':'labels_ready' if len(labels)>=query['sample_count'] else 'insufficient_labels',
            'labels':labels,'excluded':excluded,'dialect':query['dialect']}
