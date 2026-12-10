"""Seed a new catalog and replay the local service in an isolated store."""
import json
from pathlib import Path

from domain.commands import OPERATIONS
from domain import (
    candidate_gates,
    gloss_judgments,
    gloss_queries,
    lesson_shards,
    shadow_rankings,
    teaching_clips,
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
    for body in catalog['teaching_clips']:
        teaching_clips.register(conn, body, "admin")
    for body in catalog['gloss_queries']:
        gloss_queries.register(conn, body, "admin")
    for body in catalog['gloss_judgments']:
        gloss_judgments.register(conn, body, "admin")
    for body in catalog['shadow_rankings']:
        shadow_rankings.register(conn, body, "admin")
    for body in catalog['candidate_gates']:
        candidate_gates.register(conn, body, "admin")
    for body in catalog.get('lessons', []):
        lesson_shards.register_lesson(conn, body, "admin")
    for body in catalog.get('lesson_shards', []):
        lesson_shards.register_shard(conn, body, "admin")
    conn.execute("INSERT INTO service_metadata(name, value) VALUES ('demo_catalog', 'ready')")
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
