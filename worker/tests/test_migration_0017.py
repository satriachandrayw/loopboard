"""Migration 0017: items carry the agent's last heartbeat (docs/design-task-page-f.md § The heartbeat marker).

Expand-only: two nullable columns on `items`; every row and column the live code reads stays as it was."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO = "0016_comment_kind.sql"
MIGRATION = "0017_item_beat.sql"


async def seeded_0016():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def test_0017_keeps_rows():
    db, repo = await seeded_0016()
    before = await repo.query("select * from items order by id")
    assert before, "the seed has items"
    db.apply_migrations(upto=MIGRATION)
    after = await repo.query("select * from items order by id")
    assert [{k: v for k, v in r.items() if k not in ("beat_at", "beat_note")} for r in after] == before
    assert all(r["beat_at"] is None and r["beat_note"] is None for r in after)


async def test_0017_caps_the_note_at_120():
    db, repo = await seeded_0016()
    db.apply_migrations(upto=MIGRATION)
    iid = (await repo.first("select id from items"))["id"]
    await repo.execute("update items set beat_at = 5, beat_note = ? where id = ?", ("x" * 120, iid))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update items set beat_note = ? where id = ?", ("x" * 121, iid))
