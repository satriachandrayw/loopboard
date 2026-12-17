"""Migration 0021: a project's read-only context from its wiki hub (GitHub issue #42).

Expand-only: one new table; every row the live code reads stays as it was."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO = "0020_item_wait.sql"
MIGRATION = "0021_project_context.sql"
TABLES = ("projects", "epics", "items", "tasks", "events")


async def seeded_0020():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def test_0021_keeps_rows():
    db, repo = await seeded_0020()
    before = {t: await repo.query(f"select * from {t} order by id") for t in TABLES}
    db.apply_migrations(upto=MIGRATION)
    assert {t: await repo.query(f"select * from {t} order by id") for t in TABLES} == before
    assert await repo.query("select * from project_contexts") == []


async def test_0021_one_context_per_known_project():
    db, repo = await seeded_0020()
    db.apply_migrations(upto=MIGRATION)
    await repo.execute("pragma foreign_keys = on")
    await repo.execute("insert into project_contexts(project_id, source, synced_at) values (1, 'wiki', 5)")
    row = await repo.first("select topics, hub_path, summary from project_contexts")
    assert row == {"topics": "[]", "hub_path": None, "summary": None}
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("insert into project_contexts(project_id, source, synced_at) values (1, 'wiki', 6)")
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("insert into project_contexts(project_id, source, synced_at) values (99, 'wiki', 6)")
