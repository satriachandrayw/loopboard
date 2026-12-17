import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

TABLES = ("projects", "epics", "items", "tasks", "events", "relations", "decisions", "doc_links")
UPTO = "0013_key_redirects.sql"
MIGRATION = "0014_source_text.sql"


async def seeded_0013():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def snapshot(repo):
    return {t: await repo.query(f"select * from {t} order by rowid") for t in TABLES}


async def test_0014_keeps_every_existing_row():
    db, repo = await seeded_0013()
    before = await snapshot(repo)
    assert before["items"] and before["tasks"]
    db.apply_migrations(upto=MIGRATION)
    after = await snapshot(repo)
    assert all(r["body"] is None and r["done_means"] is None for r in after["items"])
    assert all(r["text_from_source"] == 0 for r in after["tasks"])
    after["items"] = [{k: v for k, v in r.items() if k not in ("body", "done_means")} for r in after["items"]]
    after["tasks"] = [{k: v for k, v in r.items() if k != "text_from_source"} for r in after["tasks"]]
    assert after == before


async def test_0014_text_from_source_is_0_or_1():
    db, repo = await seeded_0013()
    db.apply_migrations(upto=MIGRATION)
    await repo.execute("update tasks set text_from_source = 1")
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update tasks set text_from_source = 2")
