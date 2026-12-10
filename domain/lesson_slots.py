"""按课程技能、讲师排班、设备种类和有效余位释放候选课次。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('skill', 'station', 'station_kind', 'starts', 'ends', 'enrolled', 'limit_n', 'coach')
TABLE = 'lesson_slots'


def values_for(conn, body):
    values = {
        'skill': read(body, 'skill', 'code'),
        'station': read(body, 'station', 'code'),
        'station_kind': read(body, 'station_kind', 'choice:prep-desk:plating-desk:review-table'),
        'starts': read(body, 'starts', 'int:0:1000000'),
        'ends': read(body, 'ends', 'int:1:1000000'),
        'enrolled': read(body, 'enrolled', 'int:0:1000'),
        'limit_n': read(body, 'limit_n', 'int:1:1000'),
        'coach': read(body, 'coach', 'text'),
    }
    require(conn, 'kitchen_skills', values['skill'], live=True)
    require(conn, 'station_blocks', values['station'], live=True)
    if values['starts']>=values['ends'] or values['enrolled']>values['limit_n']:
        raise BusinessError('Lesson schedule or classroom occupancy conflicts')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM lesson_slots_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO lesson_slots_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO lesson_slots(code, skill, station, station_kind, starts, ends, enrolled, limit_n, coach) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE lesson_slots SET skill=?, station=?, station_kind=?, starts=?, ends=?, enrolled=?, limit_n=?, coach=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE lesson_slots SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM lesson_slots WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'skill': 'code', 'station': 'code', 'station_kind': 'choice:prep-desk:plating-desk:review-table', 'starts': 'int:0:1000000', 'ends': 'int:1:1000000', 'enrolled': 'int:0:1000', 'limit_n': 'int:1:1000', 'coach': 'text'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    from domain import station_blocks,kitchen_skills
    lesson = require(conn,TABLE,read(body,'code','code'))
    dependency = kitchen_skills.evaluate(conn,{'code':lesson['skill']},role)
    station = station_blocks.evaluate(conn,{'code':lesson['station'],'start':lesson['starts'],'end':lesson['ends']},role)
    if lesson['withdrawn'] or dependency['status']!='prerequisites_ready' or station['status']!='ready' or station.get('kind')!=lesson['station_kind']:
        return {'status':'lesson_hold','remaining':0}
    slots = min(lesson['limit_n']-lesson['enrolled'],station['free'])
    skill = require(conn,'kitchen_skills',lesson['skill'])
    return {'status':'selectable' if slots else 'full','remaining':slots,'depends':dependency['dependencies'],
            'lesson_revision':lesson['revision'],'station_revision':station['station_revision'],'skill_revision':skill['revision']}
