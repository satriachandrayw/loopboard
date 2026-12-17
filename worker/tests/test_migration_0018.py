"""Migration 0018: an item's beat says whether its run is idle at its prompt (GitHub issue #26).

Expand-only: one nullable column on `items`; every row and column the live code reads stays as it was."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO = "0017_item_beat.sql"
MIGRATION = "0018_item_beat_idle.sql"


async def seeded_0017():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def test_0018_keeps_rows():
    db, repo = await seeded_0017()
    before = await repo.query("select * from items order by id")
    assert before, "the seed has items"
    db.apply_migrations(upto=MIGRATION)
    after = await repo.query("select * from items order by id")
    assert [{k: v for k, v in r.items() if k != "beat_idle"} for r in after] == before
    assert all(r["beat_idle"] is None for r in after)


async def test_0018_takes_only_null_or_1():
    db, repo = await seeded_0017()
    db.apply_migrations(upto=MIGRATION)
    iid = (await repo.first("select id from items"))["id"]
    await repo.execute("update items set beat_at = 5, beat_idle = 1 where id = ?", (iid,))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update items set beat_idle = 0 where id = ?", (iid,))
