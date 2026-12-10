"""在有向先修图、设备余位、时间不冲突的前提下动态推荐个人组合，优先目标完成再选偏好。"""
import json
import math
from runtime.errors import BusinessError
from runtime.records import active, expect, pick, read, require, rows, terms


FIELDS = ('learner', 'goals', 'week', 'between_minutes', 'start_after', 'must_finish', 'advisor')
TABLE = 'learning_paths'


def values_for(conn, body):
    values = {
        'learner': read(body, 'learner', 'code'),
        'goals': read(body, 'goals', 'text'),
        'week': read(body, 'week', 'code'),
        'between_minutes': read(body, 'between_minutes', 'int:0:90'),
        'start_after': read(body, 'start_after', 'int:0:1000000'),
        'must_finish': read(body, 'must_finish', 'int:1:1000000'),
        'advisor': read(body, 'advisor', 'text'),
    }
    require(conn, 'learner_profiles', values['learner'], live=True)
    if values['start_after']>=values['must_finish']:
        raise BusinessError('Curriculum path requires at least one minute')
    return values


def current(conn, body, role):
    """Return the current record, including explicit withdrawal state."""
    return require(conn, TABLE, read(body, 'code', 'code'))


def revisions(conn, body, role):
    item = current(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM learning_paths_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO learning_paths_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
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
        'INSERT INTO learning_paths(code, learner, goals, week, between_minutes, start_after, must_finish, advisor) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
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
        'UPDATE learning_paths SET learner=?, goals=?, week=?, between_minutes=?, start_after=?, must_finish=?, advisor=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in FIELDS), previous['code']),
    )
    return remember(conn, previous['code'], role, 'revised')


def withdraw(conn, body, role):
    expect(body, ('code', 'if_revision'))
    previous = checked_revision(conn, body)
    conn.execute(
        'UPDATE learning_paths SET withdrawn=1, revision=revision+1 WHERE code=?',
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
    matches = rows(conn, f'SELECT * FROM learning_paths WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit-1]['code'] if len(matches) > limit else None}


def values_for_filter(column, body):
    policies = {'learner': 'code', 'goals': 'text', 'week': 'code', 'between_minutes': 'int:0:90', 'start_after': 'int:0:1000000', 'must_finish': 'int:1:1000000', 'advisor': 'text'}
    return read(body, column, policies[column])


def evaluate(conn, body, role):
    from domain import learner_profiles,lesson_slots,kitchen_skills
    path = require(conn,TABLE,read(body,'code','code'),live=True)
    learner = require(conn,'learner_profiles',path['learner'])
    profile = learner_profiles.evaluate(conn,{'code':path['learner'],'goals':path['goals']},role)
    if profile['status']!='available':
        return {'status':'review_profile','lessons':[]}
    goals = set(profile['goals']); known = set(profile['done']); wanted = set(goals)
    for goal in goals:
        graph = kitchen_skills.evaluate(conn,{'code':goal},role)
        if graph['status']!='prerequisites_ready':
            return {'status':'curriculum_hold','lessons':[]}
        wanted.update(graph['dependencies'])
    start = max(learner['available_from'],path['start_after']); finish = min(learner['available_until'],path['must_finish'])
    options = []
    for lesson in rows(conn,'SELECT * FROM lesson_slots WHERE withdrawn=0 ORDER BY starts,code'):
        if lesson['skill'] not in wanted-known or not start<=lesson['starts']<lesson['ends']<=finish:
            continue
        skill = require(conn,'kitchen_skills',lesson['skill'])
        if not learner['allows_practice'] and skill['classroom']=='practice':
            continue
        resources = lesson_slots.evaluate(conn,{'code':lesson['code']},role)
        if resources['status']=='selectable':
            options.append((lesson,skill,resources))
    # Enumerate chronologically feasible sequences; at most six lessons per profile.
    best_key, best = None, []
    def visit(offset,clock,earned,effort,score,taken):
        nonlocal best_key,best
        objective = (-len(goals & earned),-score,len(taken),clock,tuple(item['lesson'] for item in taken))
        if best_key is None or objective<best_key:
            best_key,best = objective,taken
        if len(taken)>=learner['max_units']:
            return
        for i in range(offset,len(options)):
            lesson,skill,capacity = options[i]
            if lesson['starts']<clock or skill['code'] in earned or not set(capacity['depends'])<=earned:
                continue
            if effort+skill['effort']>learner['effort_limit']:
                continue
            bonus = 1/(len(taken)+1) if skill['category'] in profile['preferred'] else 0
            evidence = {'lesson':lesson['code'],'skill':skill['code'],'start':lesson['starts'],'end':lesson['ends'],
                        'station_revision':capacity['station_revision'],'lesson_revision':capacity['lesson_revision'],'skill_revision':capacity['skill_revision']}
            visit(i+1,lesson['ends']+path['between_minutes'],earned|{skill['code']},effort+skill['effort'],score+bonus,taken+[evidence])
    visit(0,start,known,0,0,[])
    achieved = {row['skill'] for row in best}
    return {'status':'complete_path' if goals<=achieved|known else 'seek_advisor','lessons':best,
            'missing':sorted(goals-achieved-known),'profile_revision':learner['revision'],'path_revision':path['revision']}
