"""检查实操整个课次是否落在开放台位以及剩余设备。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('kind', 'opens', 'closes', 'capacity', 'held', 'enabled', 'zone')
TABLE = 'station_blocks'


def values_for(conn, body):
    values = {
        'kind': read(body, 'kind', 'choice:prep-desk:plating-desk:review-table'),
        'opens': read(body, 'opens', 'int:0:1000000'),
        'closes': read(body, 'closes', 'int:1:1000000'),
        'capacity': read(body, 'capacity', 'int:1:1000'),
        'held': read(body, 'held', 'int:0:1000'),
        'enabled': read(body, 'enabled', 'flag'),
        'zone': read(body, 'zone', 'text'),
    }
    if values['opens']>=values['closes'] or values['held']>values['capacity']:
        raise BusinessError('Station availability cannot have negative seats or time')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM station_blocks_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO station_blocks_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO station_blocks(code, kind, opens, closes, capacity, held, enabled, zone) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE station_blocks SET kind=?, opens=?, closes=?, capacity=?, held=?, enabled=?, zone=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE station_blocks SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM station_blocks WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'kind': 'choice:prep-desk:plating-desk:review-table', 'opens': 'int:0:1000000', 'closes': 'int:1:1000000', 'capacity': 'int:1:1000', 'held': 'int:0:1000', 'enabled': 'flag', 'zone': 'text'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    block = require(conn,TABLE,read(body,'code','code'))
    start = read(body,'start','int:0:1000000'); end = read(body,'end','int:1:1000000')
    if start>=end or block['withdrawn'] or not block['enabled'] or start<block['opens'] or end>block['closes']:
        return {'status':'no_station','free':0}
    free = block['capacity']-block['held']
    return {'status':'ready' if free else 'no_station','free':free,
            'station_revision':block['revision'],'kind':block['kind'],'zone':block['zone']}
