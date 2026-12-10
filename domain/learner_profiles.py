"""计算个人先修、可上课时段及现有偏好，不把已修课再次列为缺口。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('done', 'preferred', 'available_from', 'available_until', 'effort_limit', 'max_units', 'allows_practice')
TABLE = 'learner_profiles'


def values_for(conn, body):
    values = {
        'done': read(body, 'done', 'text'),
        'preferred': read(body, 'preferred', 'text'),
        'available_from': read(body, 'available_from', 'int:0:1000000'),
        'available_until': read(body, 'available_until', 'int:1:1000000'),
        'effort_limit': read(body, 'effort_limit', 'int:1:40'),
        'max_units': read(body, 'max_units', 'int:1:6'),
        'allows_practice': read(body, 'allows_practice', 'flag'),
    }
    if values['available_from']>=values['available_until']:
        raise BusinessError('Learner availability interval cannot be reversed')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM learner_profiles_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO learner_profiles_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO learner_profiles(code, done, preferred, available_from, available_until, effort_limit, max_units, allows_practice) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE learner_profiles SET done=?, preferred=?, available_from=?, available_until=?, effort_limit=?, max_units=?, allows_practice=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE learner_profiles SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM learner_profiles WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'done': 'text', 'preferred': 'text', 'available_from': 'int:0:1000000', 'available_until': 'int:1:1000000', 'effort_limit': 'int:1:40', 'max_units': 'int:1:6', 'allows_practice': 'flag'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    student = require(conn,TABLE,read(body,'code','code'))
    requested = set(read(body,'goals').split())
    known = set(student['done'].split())-{'none'}
    if student['withdrawn']:
        return {'status':'no_preferences','goals':[]}
    missing = [code for code in sorted(requested|known) if pick(conn,'kitchen_skills',code) is None]
    if missing:
        return {'status':'unknown_skill','goals':[],'unknown':missing}
    return {'status':'available','done':sorted(known),'goals':sorted(requested-known),
            'profile_revision':student['revision'],'preferred':sorted(terms(student['preferred']))}
