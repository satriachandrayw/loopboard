import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

TABLES = ("projects", "epics", "items", "tasks", "events", "relations", "decisions", "doc_links")
UPTO = "0014_source_text.sql"
MIGRATION = "0015_progress.sql"


async def seeded_0014():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def snapshot(repo):
    return {t: await repo.query(f"select * from {t} order by rowid") for t in TABLES}


async def test_0015_keeps_rows():
    db, repo = await seeded_0014()
    before = await snapshot(repo)
    assert before["items"] and before["tasks"]
    db.apply_migrations(upto=MIGRATION)
    assert await snapshot(repo) == before
    assert await repo.query("select * from progress") == []


async def test_0015_one_line_per_item_and_ref_and_checks():
    db, repo = await seeded_0014()
    db.apply_migrations(upto=MIGRATION)
    item_id = (await repo.first("select id from items order by id"))["id"]
    ins = "insert into progress(item_id, ref, at, by, kind, text, created_at) values (?,?,?,?,?,?,1)"
    await repo.execute(ins, (item_id, "e1", 1, "bot", "comment", "Ready."))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(ins, (item_id, "e1", 2, "bot", "comment", "Again."))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(ins, (item_id, "e2", 1, "bot", "chat", "Unknown kind."))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(ins, (item_id, "e3", 1, "bot", "comment", ""))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(ins, (item_id, "e4", 1, "bot", "comment", "x" * 301))
