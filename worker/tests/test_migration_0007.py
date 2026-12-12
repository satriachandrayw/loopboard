import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

TABLES = ("projects", "epics", "items", "tasks", "events", "relations", "decisions")
UPTO = "0006_decision_context.sql"
MIGRATION = "0007_lifecycle_evidence.sql"


async def seeded_0006():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def snapshot(repo):
    return {t: await repo.query(f"select * from {t} order by rowid") for t in TABLES}


async def test_0007_keeps_every_existing_row():
    db, repo = await seeded_0006()
    before = await snapshot(repo)
    assert before["tasks"]
    db.apply_migrations(upto=MIGRATION)
    after = await snapshot(repo)
    assert all(t["work_kind"] is None for t in after["tasks"])
    after["tasks"] = [{k: v for k, v in t.items() if k != "work_kind"} for t in after["tasks"]]
    assert after == before


async def test_0007_copies_epic_urls():
    db, repo = await seeded_0006()
    await repo.execute("update epics set spec_url = 'https://acme.test/spec', plan_url = 'https://acme.test/plan', "
                       "home_url = 'https://acme.test/home' where key = 'DEMO-E1'")
    await repo.execute("update epics set spec_url = '  ' where key = 'SAMPLE-E1'")
    db.apply_migrations(upto=MIGRATION)
    rows = await repo.query("select d.*, e.key from doc_links d join epics e on e.id = d.subject_id order by d.role")
    assert [(r["key"], r["subject_type"], r["kind"], r["role"], r["ref"], r["title"], r["added_by"]) for r in rows] == [
        ("DEMO-E1", "epic", "url", "design", "https://acme.test/spec", "https://acme.test/spec", "migration"),
        ("DEMO-E1", "epic", "url", "other", "https://acme.test/home", "https://acme.test/home", "migration"),
        ("DEMO-E1", "epic", "url", "plan", "https://acme.test/plan", "https://acme.test/plan", "migration"),
    ]
    assert all(isinstance(r["added_at"], int) and r["added_at"] > 0 for r in rows)


async def test_0007_doc_link_checks():
    db, repo = await seeded_0006()
    db.apply_migrations(upto=MIGRATION)
    ins = ("insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
           "values (?, 1, ?, 'designs/A.md', 'A', ?, 'w', 1)")
    await repo.execute(ins, ("task", "note", "design"))
    for args in (("task", "note", "idea"), ("task", "file", "design"), ("story", "note", "plan"),
                 ("task", "note", "design")):
        with pytest.raises(sqlite3.IntegrityError):
            await repo.execute(ins, args)
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update tasks set work_kind = 'docs' where id = 1")
    await repo.execute("update tasks set work_kind = 'other' where id = 1")
