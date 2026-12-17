import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

TABLES = ("projects", "epics", "items", "tasks", "events", "relations", "decisions", "doc_links")
UPTO = "0007_lifecycle_evidence.sql"
MIGRATION = "0008_auto_filing.sql"


async def seeded_0007():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def snapshot(repo):
    return {t: await repo.query(f"select * from {t} order by rowid") for t in TABLES}


async def test_0008_keeps_every_existing_row():
    db, repo = await seeded_0007()
    before = await snapshot(repo)
    assert before["items"]
    db.apply_migrations(upto=MIGRATION)
    after = await snapshot(repo)
    assert all(i["branch"] is None and i["closes"] is None for i in after["items"])
    after["items"] = [{k: v for k, v in i.items() if k not in ("branch", "closes")} for i in after["items"]]
    assert after == before
    assert await repo.query("select * from filing_suggestions") == []


async def test_0008_suggestion_checks():
    db, repo = await seeded_0007()
    db.apply_migrations(upto=MIGRATION)
    ok = ("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, reasons, "
          "state, created_at, updated_at) values (?, 1, ?, 2, 0.5, 1, '[]', ?, 1, 1)")
    await repo.execute(ok, ("item", "task", "open"))
    for bad in (("epic", "task", "open"), ("item", "item", "open"), ("item", "task", "maybe")):
        with pytest.raises(sqlite3.IntegrityError):
            await repo.execute(ok, bad)
    with pytest.raises(sqlite3.IntegrityError):  # one row per subject and target
        await repo.execute(ok, ("item", "task", "dismissed"))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update items set branch = ? where rowid = (select min(rowid) from items)", ("x" * 201,))
