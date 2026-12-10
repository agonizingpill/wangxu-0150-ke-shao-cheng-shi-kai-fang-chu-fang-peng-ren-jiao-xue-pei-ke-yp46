"""Seed a new catalog and replay the local service in an isolated store."""
import json
from pathlib import Path

from domain.commands import OPERATIONS
from domain import (
    kitchen_skills,
    station_blocks,
    lesson_slots,
    learner_profiles,
    learning_paths,
    table_maintenance,
)
from runtime.errors import BusinessError

DAY = Path(__file__).resolve().parents[1] / "fixtures" / "day.json"


def sample():
    return json.loads(DAY.read_text(encoding="utf-8"))


def seed(conn):
    catalog = sample()['catalog']
    existing = conn.execute("SELECT value FROM service_metadata WHERE name='demo_catalog'").fetchone()
    result = {name: len(records) for name, records in catalog.items()}
    if existing is not None:
        return result
    for body in catalog['kitchen_skills']:
        kitchen_skills.register(conn, body, "admin")
    for body in catalog['station_blocks']:
        station_blocks.register(conn, body, "admin")
    for body in catalog['lesson_slots']:
        lesson_slots.register(conn, body, "admin")
    for body in catalog['learner_profiles']:
        learner_profiles.register(conn, body, "admin")
    for body in catalog['learning_paths']:
        learning_paths.register(conn, body, "admin")
    # 南班六桌与 32 堂五分钟短课的逐桌台账（故事场景，幂等）。
    south_result = table_maintenance.seed_south(conn)
    conn.execute("INSERT INTO service_metadata(name, value) VALUES ('demo_catalog', 'ready')")
    result['south_shift'] = south_result
    return result


def demo(conn):
    transcript = []
    for label, command, role, body, expected in sample()['steps']:
        handler, roles = OPERATIONS[command]
        assert role in roles
        try:
            response = handler(conn, body, role)
        except BusinessError as error:
            response = error.payload()
        for field, value in expected.items():
            if response.get(field) != value:
                raise RuntimeError(f'{label}: {field} expected {value!r}, actual {response.get(field)!r}')
        transcript.append({'stage': label, 'command': command, 'request': body, 'result': response})
    return {'transcript': transcript}
