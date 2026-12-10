"""递归展开技能前置依赖，检测图中环和不存在的先修。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('category', 'label', 'requires', 'effort', 'classroom', 'valid_group')
TABLE = 'kitchen_skills'


def values_for(conn, body):
    values = {
        'category': read(body, 'category', 'choice:preparation:presentation:coordination'),
        'label': read(body, 'label', 'text'),
        'requires': read(body, 'requires', 'text'),
        'effort': read(body, 'effort', 'int:1:10'),
        'classroom': read(body, 'classroom', 'choice:practice:discussion'),
        'valid_group': read(body, 'valid_group', 'code'),
    }

    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM kitchen_skills_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO kitchen_skills_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO kitchen_skills(code, category, label, requires, effort, classroom, valid_group) VALUES (?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE kitchen_skills SET category=?, label=?, requires=?, effort=?, classroom=?, valid_group=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE kitchen_skills SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM kitchen_skills WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'category': 'choice:preparation:presentation:coordination', 'label': 'text', 'requires': 'text', 'effort': 'int:1:10', 'classroom': 'choice:practice:discussion', 'valid_group': 'code'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    code = read(body,'code','code')
    dependencies,visiting,visited = set(),set(),set()
    failures = []
    def visit(key):
        if key in visiting:
            failures.append('cycle:'+key)
            return
        if key in visited:
            return
        skill = pick(conn,TABLE,key)
        if not skill or skill['withdrawn']:
            failures.append('missing:'+key)
            return
        visiting.add(key)
        for predecessor in sorted(set(skill['requires'].split())-{'none'}):
            dependencies.add(predecessor)
            visit(predecessor)
        visiting.remove(key)
        visited.add(key)
    visit(code)
    return {'status':'hold_curriculum' if failures else 'prerequisites_ready',
            'dependencies':sorted(dependencies-{code}),'problems':sorted(set(failures))}
