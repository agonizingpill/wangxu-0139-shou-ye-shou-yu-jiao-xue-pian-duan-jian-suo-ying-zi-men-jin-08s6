"""去重并复查候选授权，按真实排序位置计算每个词的 nDCG 差值。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('query', 'revision_tag', 'candidate', 'baseline', 'arrival', 'query_seen')
TABLE = 'shadow_rankings'


def values_for(conn, body):
    values = {
        'query': read(body, 'query', 'code'),
        'revision_tag': read(body, 'revision_tag', 'code'),
        'candidate': read(body, 'candidate', 'text'),
        'baseline': read(body, 'baseline', 'text'),
        'arrival': read(body, 'arrival', 'int:0:10000000'),
        'query_seen': read(body, 'query_seen', 'int:1:1000000'),
    }
    require(conn, 'gloss_queries', values['query'], live=True)

    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM shadow_rankings_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO shadow_rankings_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO shadow_rankings(code, query, revision_tag, candidate, baseline, arrival, query_seen) VALUES (?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE shadow_rankings SET query=?, revision_tag=?, candidate=?, baseline=?, arrival=?, query_seen=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE shadow_rankings SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM shadow_rankings WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'query': 'code', 'revision_tag': 'code', 'candidate': 'text', 'baseline': 'text', 'arrival': 'int:0:10000000', 'query_seen': 'int:1:1000000'}
    return read(body, column, policies[column])


def dcg(scores):
    return math.fsum((2**score-1)/math.log2(index+2) for index, score in enumerate(scores))


def evaluate(conn, body, role):
    from domain import gloss_judgments,teaching_clips
    event = require(conn,TABLE,read(body,'code','code'),live=True)
    labels = gloss_judgments.evaluate(conn,{'query':event['query']},role)
    query = require(conn,'gloss_queries',event['query'])
    found = {'dialect':query['dialect'],'query':query['code'],'revision_tag':event['revision_tag']}
    tested = event['candidate'].split()[:10]
    if len(tested)!=len(set(tested)):
        return {**found,'status':'duplicates','delta':None}
    hidden = [item for item in tested if teaching_clips.evaluate(conn,{'code':item,'dialect':query['dialect']},role)['status']!='playable']
    if hidden:
        return {**found,'status':'hidden_candidate','delta':None,'hidden':hidden}
    if labels['status']!='labels_ready' or event['query_seen']!=query['revision']:
        return {**found,'status':'labels_missing','delta':None}
    scores = labels['labels']
    ceiling = dcg(sorted(scores.values(),reverse=True)[:10])
    if not ceiling:
        return {**found,'status':'zero_relevance','delta':None}
    candidate = dcg([scores.get(item,0) for item in tested])/ceiling
    baseline_positions = dict.fromkeys(event['baseline'].split()[:10])
    baseline = dcg([scores.get(item,0) for item in baseline_positions])/ceiling
    return {**found,'status':'measured','delta':round(candidate-baseline,8),'candidate_ndcg':round(candidate,8),
            'baseline_ndcg':round(baseline,8),'asset_order':tested}
