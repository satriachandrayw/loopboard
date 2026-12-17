"""Migration 0020: an item carries its scheduled wait (GitHub issue #7).

Expand-only: three nullable columns on `items`; every row and column the live code reads stays as it was."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO = "0019_decision_asked_in.sql"
MIGRATION = "0020_item_wait.sql"
NEW = ("wait_known", "wait_until", "wait_event")


async def seeded_0019():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def test_0020_keeps_rows():
    db, repo = await seeded_0019()
    before = await repo.query("select * from items order by id")
    assert before, "the seed has items"
    db.apply_migrations(upto=MIGRATION)
    after = await repo.query("select * from items order by id")
    assert [{k: v for k, v in r.items() if k not in NEW} for r in after] == before
    assert all(r[k] is None for r in after for k in NEW)


async def test_0020_known_takes_only_null_or_1():
    db, repo = await seeded_0019()
    db.apply_migrations(upto=MIGRATION)
    iid = (await repo.first("select id from items"))["id"]
    await repo.execute("update items set wait_known = 1, wait_until = 5, wait_event = 'x' where id = ?", (iid,))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update items set wait_known = 0 where id = ?", (iid,))
