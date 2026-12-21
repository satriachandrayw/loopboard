"""Migration 0022: what a pull request changes, on its item (GitHub issue #46).

Expand-only: one new nullable column; every row the live code reads stays as it was."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO = "0021_project_context.sql"
MIGRATION = "0022_item_change_scope.sql"
TABLES = ("projects", "epics", "items", "tasks", "events")


async def seeded_0021():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def test_0022_keeps_rows():
    db, repo = await seeded_0021()
    before = {t: await repo.query(f"select * from {t} order by id") for t in TABLES}
    db.apply_migrations(upto=MIGRATION)
    after = {t: await repo.query(f"select * from {t} order by id") for t in TABLES}
    assert all(r.pop("change_scope") is None for r in after["items"])
    assert after == before


async def test_0022_takes_only_known_scopes():
    db, repo = await seeded_0021()
    db.apply_migrations(upto=MIGRATION)
    item = (await repo.first("select id from items"))["id"]
    await repo.execute("update items set change_scope = 'docs' where id = ?", (item,))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update items set change_scope = 'readme' where id = ?", (item,))
