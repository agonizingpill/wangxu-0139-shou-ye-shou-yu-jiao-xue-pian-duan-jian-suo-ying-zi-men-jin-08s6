"""逐方言和有效样本重验候选发布阀，失败时线上使用经版权筛过的基线。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('revision_tag', 'oldest_sample', 'minimum_each', 'max_drop', 'preferred', 'release_group')
TABLE = 'candidate_gates'


def values_for(conn, body):
    values = {
        'revision_tag': read(body, 'revision_tag', 'code'),
        'oldest_sample': read(body, 'oldest_sample', 'int:0:10000000'),
        'minimum_each': read(body, 'minimum_each', 'int:1:1000'),
        'max_drop': read(body, 'max_drop', 'real:0:1'),
        'preferred': read(body, 'preferred', 'choice:baseline:candidate'),
        'release_group': read(body, 'release_group', 'text'),
    }

    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM candidate_gates_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO candidate_gates_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO candidate_gates(code, revision_tag, oldest_sample, minimum_each, max_drop, preferred, release_group) VALUES (?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE candidate_gates SET revision_tag=?, oldest_sample=?, minimum_each=?, max_drop=?, preferred=?, release_group=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE candidate_gates SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM candidate_gates WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'revision_tag': 'code', 'oldest_sample': 'int:0:10000000', 'minimum_each': 'int:1:1000', 'max_drop': 'real:0:1', 'preferred': 'choice:baseline:candidate', 'release_group': 'text'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    from domain import shadow_rankings,teaching_clips
    gate = require(conn,TABLE,read(body,'code','code'),live=True)
    query = require(conn,'gloss_queries',read(body,'query','code'),live=True)
    samples = rows(conn,"""SELECT * FROM shadow_rankings WHERE revision_tag=? AND withdrawn=0 AND arrival>=?
           ORDER BY arrival DESC,code""",(gate['revision_tag'],gate['oldest_sample']))
    deltas = {'north':[],'south':[]}
    evaluated, failures = {}, []
    seen = set()
    for row in samples:
        if row['query'] in seen:
            continue
        seen.add(row['query'])
        result = shadow_rankings.evaluate(conn,{'code':row['code']},role)
        evaluated[row['query']] = (row,result)
        if result['status']=='measured':
            deltas[result['dialect']].append(result['delta'])
        else:
            failures.append(result['status'])
    for area,values in deltas.items():
        if len(values)<gate['minimum_each']:
            failures.append('coverage_'+area)
        if values and math.fsum(values)/len(values) < -gate['max_drop']:
            failures.append('regression_'+area)
    selected = evaluated.get(query['code'])
    if not selected:
        return {'status':'unserved','clips':[],'warnings':failures}
    row, result = selected
    live = not failures and gate['preferred']=='candidate'
    ranking = result['asset_order'] if live else row['baseline'].split()[:10]
    clips = [teaching_clips.evaluate(conn,{'code':code,'dialect':query['dialect']},role) for code in dict.fromkeys(ranking)]
    return {'status':'candidate' if live else 'baseline','warnings':failures,
            'clips':[clip for clip in clips if clip['status']=='playable'],'release_revision':gate['revision']}
