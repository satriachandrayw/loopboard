import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

TABLES = ("projects", "epics", "items", "tasks", "events", "relations", "decisions", "doc_links",
          "filing_suggestions")
UPTO = "0009_close_decided_ask_tasks.sql"
MIGRATION = "0010_filing_format.sql"
NEW = {"tasks": ("change_type", "change_type_source", "change_type_confidence", "likely_duplicate_of"),
       "epics": ("change_type", "change_type_source", "change_type_confidence"),
       "items": ("labels", "named_key")}


async def seeded_0009():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def snapshot(repo):
    return {t: await repo.query(f"select * from {t} order by rowid") for t in TABLES}


async def test_0010_keeps_every_existing_row():
    db, repo = await seeded_0009()
    before = await snapshot(repo)
    assert before["items"] and before["tasks"] and before["epics"]
    db.apply_migrations(upto=MIGRATION)
    after = await snapshot(repo)
    for table, cols in NEW.items():
        assert all(r[c] is None for r in after[table] for c in cols), table
        after[table] = [{k: v for k, v in r.items() if k not in cols} for r in after[table]]
    assert after == before


async def test_0010_checks():
    db, repo = await seeded_0009()
    db.apply_migrations(upto=MIGRATION)
    tid = (await repo.first("select id from tasks"))["id"]
    await repo.execute("update tasks set change_type = 'tech-debt', change_type_source = 'ai', "
                       "change_type_confidence = 0.5 where id = ?", (tid,))
    for bad in ("change_type = 'story'", "change_type_source = 'guess'", "change_type_confidence = 1.5"):
        with pytest.raises(sqlite3.IntegrityError):
            await repo.execute(f"update tasks set {bad} where id = ?", (tid,))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update epics set change_type = 'feature'")
