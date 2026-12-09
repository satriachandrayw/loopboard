import pytest

from tests.test_migration_0002 import seeded_0001

TABLES = ("projects", "epics", "items", "tasks", "events", "relations")
UPTO = "0003_ask_fields.sql"


async def seeded_0003():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def ask(repo, key, *, code, question="Ship it?", status=None):
    await repo.execute("update tasks set reply_code = ?, question = ?, answer_how = 'Reply yes.' where key = ?",
                       (code, question, key))
    if status:
        await repo.execute("update tasks set status = ? where key = ?", (status, key))


async def counts(repo):
    return {t: (await repo.first(f"select count(*) as n from {t}"))["n"] for t in TABLES}


async def test_0004_keeps_every_existing_row():
    db, repo = await seeded_0003()
    before = await counts(repo)
    tasks_before = await repo.query("select * from tasks order by id")
    db.apply_migrations(upto="0004_decisions.sql")
    assert await counts(repo) == before
    assert await repo.query("select * from tasks order by id") == tasks_before


async def test_open_ask_tasks_each_yield_one_decision():
    db, repo = await seeded_0003()
    await ask(repo, "DEMO-1", code="c-1")
    await ask(repo, "DEMO-2", code="c-2", status="in_progress")
    await ask(repo, "DEMO-3", code="c-3", status="review")
    db.apply_migrations(upto="0004_decisions.sql")
    rows = await repo.query("select d.*, t.key from decisions d join tasks t on t.id = d.task_id order by d.id")
    assert [(r["key"], r["reply_code"], r["question"]) for r in rows] == [
        ("DEMO-1", "c-1", "Ship it?"), ("DEMO-2", "c-2", "Ship it?"), ("DEMO-3", "c-3", "Ship it?")]
    for n, r in enumerate(rows, 1):
        assert (r["status"], r["target"], r["link_how"], r["seq"], r["options"]) == ("open", "thread", "task", n, "[]")
        origin = await repo.first("select i.source from tasks t join items i on i.id = t.origin_item_id "
                                  "where t.id = ?", (r["task_id"],))
        assert r["answer_how"] == "Reply yes." and r["project_id"] == 1 and r["source"] == origin["source"]
    assert rows[0]["external_id"] == "1" and rows[0]["epic_id"] == 1  # item 1 is the origin of DEMO-1
    events = await repo.query("select * from decision_events order by id")
    assert [(e["decision_id"], e["kind"], e["actor"], e["via"]) for e in events] == [
        (r["id"], "decision.created", "migration", "migration") for r in rows]


async def test_done_canceled_and_codeless_tasks_yield_none():
    db, repo = await seeded_0003()
    await ask(repo, "DEMO-1", code="c-1", status="done")
    await ask(repo, "DEMO-2", code="c-2", status="canceled")
    await repo.execute("update tasks set question = 'no code' where key = 'DEMO-3'")
    db.apply_migrations(upto="0004_decisions.sql")
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0
    assert (await repo.first("select count(*) as n from decision_events"))["n"] == 0


async def test_task_without_origin_item_falls_back_to_migration_source():
    db, repo = await seeded_0003()
    await repo.execute("update tasks set origin_item_id = null where key = 'DEMO-1'")
    await ask(repo, "DEMO-1", code="c-1")
    db.apply_migrations(upto="0004_decisions.sql")
    r = await repo.first("select * from decisions")
    assert (r["source"], r["external_id"]) == ("migration", "DEMO-1")


async def test_duplicate_reply_code_aborts_and_writes_nothing():
    db, repo = await seeded_0003()
    await ask(repo, "DEMO-1", code="same")
    await ask(repo, "DEMO-2", code="same")
    with pytest.raises(Exception, match="UNIQUE"):
        db.apply_migrations(upto="0004_decisions.sql")
    assert (await repo.first("select count(*) as n from decisions"))["n"] == 0
    assert (await repo.first("select count(*) as n from decision_events"))["n"] == 0


async def test_decision_events_are_append_only():
    db, repo = await seeded_0003()
    await ask(repo, "DEMO-1", code="c-1")
    db.apply_migrations(upto="0004_decisions.sql")
    with pytest.raises(Exception, match="decision events are append-only"):
        await repo.execute("update decision_events set kind = 'x'")
    with pytest.raises(Exception, match="decision events are append-only"):
        await repo.execute("delete from decision_events")


async def test_reply_code_is_unique_after_migration():
    db, repo = await seeded_0003()
    db.apply_migrations(upto="0004_decisions.sql")
    sql = ("insert into decisions(reply_code, question, source, external_id, created_at, updated_at, status_at) "
           "values('c', 'q', 's', 'e', 1, 1, 1)")
    await repo.execute(sql)
    with pytest.raises(Exception, match="UNIQUE"):
        await repo.execute(sql)
