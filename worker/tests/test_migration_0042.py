"""Migration 0042: how a pull request stands to its repo's release (GitHub issue #119). Expand-only: new nullable columns."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO, MIGRATION = "0041_plugin_reports.sql", "0042_item_release.sql"
NEW = ("release_project_id", "release_base", "release_opened_at", "release_state", "release_role", "release_pull")


async def test_0042_keeps_rows_and_takes_only_known_words():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    before = {t: await repo.query(f"select * from {t} order by id") for t in ("items", "tasks", "events")}
    db.apply_migrations(upto=MIGRATION)
    after = {t: await repo.query(f"select * from {t} order by id") for t in before}
    assert all(r.pop(k) is None for r in after["items"] for k in NEW) and after == before
    await repo.execute("update items set release_state = 'waiting', release_role = 'back_merge'")
    for col in ("release_state", "release_role"):
        with pytest.raises(sqlite3.IntegrityError):
            await repo.execute(f"update items set {col} = 'x'")
