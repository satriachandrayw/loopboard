"""Moving epics and tasks to another project (worker/src/loopboard/moves.py), and the old keys that
keep opening them (key_redirects, migration 0013)."""
import json

import pytest

from loopboard import moves, writes
from loopboard.ingest import ingest_items
from loopboard.model import EpicIn, ItemIn, TaskIn, TaskPatch, ValidationError
from tests.test_auth import add_token, bearer

NOW = 1794556800
TS = "2026-11-12T07:00:00Z"
WORDS = ["toolapp", "acmetool"]
SPEC = dict(src="LAW", dst="CHECK", epics=["LAW-E2"], tasks=["LAW-3"], keep=["LAW-2"], words=WORDS)


def task_in(summary, epic_key=None):
    return TaskIn(summary=summary, description="What it is.", done_when="It is live.", owner="coder",
                  waiting_on="agent:coder", epic_key=epic_key)


async def gh(repo, ext, title, **kw):
    it = ItemIn(external_id=ext, title=title, status_category="review", waiting_on="human:owner",
                last_activity_at=TS, **kw)
    return await ingest_items(repo, source="github", items=[it], actor="gh", via="ingest", now=NOW)


async def seed(repo):
    """LAW (the law site) and CHECK (the product). LAW-E2 is the product's epic living in LAW."""
    for key, name in (("LAW", "Law site"), ("CHECK", "Check")):
        await writes.create_project(repo, key=key, name=name, actor="t", now=NOW)
    for project, title in (("LAW", "Site"), ("LAW", "Tool App product"), ("CHECK", "Existing")):
        await writes.create_epic(repo, project_key=project, body=EpicIn(title=title, goal="A goal.", waiting_on="agent:coder"), actor="t",
                                 now=NOW)
    await writes.create_task(repo, project_key="CHECK", body=task_in("Existing check work", "CHECK-E1"),
                             actor="t", now=NOW)  # CHECK-1
    for summary, epic in (("toolapp orders", "LAW-E2"), ("Blog author links", "LAW-E2"),
                          ("AcmeTool report", None), ("Site footer", "LAW-E1"), ("toolapp orders again", None),
                          ("Order page copy", "LAW-E2")):
        await writes.create_task(repo, project_key="LAW", body=task_in(summary, epic), actor="t", now=NOW)
    # LAW-5 merged into LAW-1: its key must keep resolving after the move too.
    await writes.merge_tasks(repo, key="LAW-5", into="LAW-1", actor="t", now=NOW)
    await gh(repo, "acme/site#1", "PR for orders", task_key="LAW-1", project_key="LAW")
    await gh(repo, "acme/site#2", "PR for blog", task_key="LAW-2", project_key="LAW")
    await gh(repo, "acme/site#3", "toolapp: search box", project_key="LAW")
    await gh(repo, "acme/site#4", "blog: new post", project_key="LAW")
    t3 = await repo.first("select id from tasks where key = 'LAW-3'")
    await repo.execute("insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
                       "values ('task', ?, 'url', 'https://x.test/plan', 'Plan', 'plan', 't', ?)", (t3["id"], NOW))
    law = await repo.first("select id from projects where key = 'LAW'")
    for code, q, task_id in (("D-1", "Ship the report?", t3["id"]), ("D-2", "Price the ToolApp report?", None),
                             ("D-3", "Publish the blog post?", None)):
        await repo.execute(
            "insert into decisions(reply_code, project_id, task_id, question, source, external_id, created_at, "
            "updated_at, status_at) values (?, ?, ?, ?, 'hermes-asks', ?, ?, ?, ?)",
            (code, law["id"], task_id, q, code, NOW, NOW, NOW))


async def keyed(repo, sql, args=()):
    return {r["key"]: r for r in await repo.query(sql, args)}


async def test_migration_0013_adds_an_empty_redirect_table_and_leaves_rows_alone():
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    db = FakeD1()
    db.apply_migrations(upto="0012_validate.sql")
    repo = Repo(db)
    # Rows as the code live before 0013 writes them (it never reads key_redirects).
    await writes.create_project(repo, key="LAW", name="Law", actor="t", now=NOW)
    await repo.execute("insert into epics(project_id, seq, key, title, manual_column, board_column, stage, "
                       "last_activity_at, created_at, updated_at) values (1, 1, 'LAW-E1', 'Site', 'todo', 'todo', "
                       "'idea', ?, ?, ?)", (NOW, NOW, NOW))
    before = await repo.query("select * from epics")
    db.apply_migrations()
    assert await repo.query("select * from epics") == [{**e, "collection": None} for e in before]  # added by 0039
    assert await repo.query("select * from key_redirects") == []


# --- the plan --------------------------------------------------------------------------------------

async def test_plan_lists_every_epic_and_task_old_to_new(repo):
    await seed(repo)
    p = await moves.plan(repo, **SPEC)
    assert p["problems"] == []
    assert [(e["old_key"], e["new_key"]) for e in p["epics"]] == [("LAW-E2", "CHECK-E2")]
    # Keys in old-key order; LAW-5 (merged into LAW-1) follows its survivor so its key keeps resolving.
    assert [(t["old_key"], t["new_key"], t["why"]) for t in p["tasks"]] == [
        ("LAW-1", "CHECK-2", "epic LAW-E2"), ("LAW-3", "CHECK-3", "listed"),
        ("LAW-5", "CHECK-4", "merged into LAW-1"), ("LAW-6", "CHECK-5", "epic LAW-E2")]
    assert [k["key"] for k in p["kept"]] == ["LAW-2"]
    # Review aids: moved with no word in it, and left behind with a word in it.
    assert [t["old_key"] for t in p["no_word"]] == ["LAW-6"]
    assert p["word_left"] == []


async def test_plan_reports_problems_instead_of_guessing(repo):
    await seed(repo)
    p = await moves.plan(repo, **{**SPEC, "tasks": ["LAW-3", "CHECK-1", "LAW-99"], "keep": ["LAW-4"]})
    assert sorted(p["problems"]) == sorted([
        "task CHECK-1 is not in LAW", "task LAW-99 not found", "kept task LAW-4 is not in a moved epic"])
    with pytest.raises(ValidationError):
        await moves.apply(repo, p, actor="hermes", now=NOW + 60)


async def test_kept_decisions_stay_even_with_a_word(repo):
    await seed(repo)
    p = await moves.plan(repo, **SPEC, keep_decisions=["D-2"])
    assert [d["reply_code"] for d in p["decisions"]] == ["D-1"]


async def test_labels_on_a_moved_task_are_a_problem(repo):
    await seed(repo)
    await writes.patch_task(repo, key="LAW-3", changes=TaskPatch(labels=["urgent"]), actor="t", now=NOW)
    p = await moves.plan(repo, **SPEC)
    assert p["problems"] == ["task LAW-3 has labels (urgent): labels are per project; remove them first"]


# --- applying it -----------------------------------------------------------------------------------

async def test_apply_moves_rows_in_place_and_keeps_their_history(repo):
    await seed(repo)
    before = await keyed(repo, "select * from tasks")
    events_before = (await repo.first("select count(*) n from events"))["n"]
    p = await moves.plan(repo, **SPEC)
    out = await moves.apply(repo, p, actor="hermes", now=NOW + 60)
    assert out["tasks"] == 4 and out["epics"] == 1
    after = await keyed(repo, "select t.*, p.key as project, e.key as epic from tasks t "
                              "join projects p on p.id = t.project_id left join epics e on e.id = t.epic_id")
    # Same rows (ids), new keys and project; the epic moved with them.
    assert after["CHECK-2"]["id"] == before["LAW-1"]["id"] and after["CHECK-2"]["epic"] == "CHECK-E2"
    assert after["CHECK-3"]["id"] == before["LAW-3"]["id"] and after["CHECK-3"]["epic"] is None
    assert after["CHECK-4"]["merged_into"] == before["LAW-1"]["id"]
    assert {k: v["project"] for k, v in after.items() if k.startswith("LAW")} == {"LAW-2": "LAW", "LAW-4": "LAW"}
    # The kept task leaves the moved epic (an epic holds only its own project's tasks).
    assert after["LAW-2"]["epic"] is None
    # Linked items follow their task; an unfiled item with a word moves, one without stays.
    items = {r["external_id"]: r for r in await repo.query(
        "select i.external_id, i.filing, p.key as project, e.key as epic from items i "
        "left join projects p on p.id = i.project_id left join epics e on e.id = i.epic_id")}
    assert (items["acme/site#1"]["project"], items["acme/site#1"]["epic"]) == ("CHECK", "CHECK-E2")
    assert (items["acme/site#2"]["project"], items["acme/site#2"]["filing"]) == ("LAW", "standalone")
    assert (items["acme/site#3"]["project"], items["acme/site#3"]["filing"]) == ("CHECK", "unfiled")
    assert items["acme/site#4"]["project"] == "LAW"
    # Decisions: linked to a moved task, or unlinked with a word, move; the rest stay.
    dec = {r["reply_code"]: r["project"] for r in await repo.query(
        "select d.reply_code, p.key as project from decisions d join projects p on p.id = d.project_id")}
    assert dec == {"D-1": "CHECK", "D-2": "CHECK", "D-3": "LAW"}
    # Doc links and earlier events stay on the same rows; each move adds an event.
    assert (await repo.first("select count(*) n from doc_links where subject_id = ?",
                             (after["CHECK-3"]["id"],)))["n"] == 1
    moved = await repo.query("select subject_type, payload from events where kind in ('task.moved', 'epic.moved')")
    assert len(moved) == 5
    assert json.loads(moved[0]["payload"])["from"] in ("LAW-E2", "LAW-1")
    assert (await repo.first("select count(*) n from events"))["n"] > events_before


async def test_old_keys_open_the_moved_task_and_epic(make_app, client_for):
    app, repo = make_app()
    await seed(repo)
    await moves.apply(repo, await moves.plan(repo, **SPEC), actor="hermes", now=NOW + 60)
    h = bearer(await add_token(repo, name="reader", scopes="read"))
    async with client_for(app) as c:
        t = await c.get("/api/tasks/LAW-3", headers=h)
        e = await c.get("/api/epics/LAW-E2", headers=h)
        merged = await c.get("/api/tasks/LAW-5", headers=h)
        missing = await c.get("/api/tasks/LAW-99", headers=h)
    assert t.status_code == 200 and (t.json()["key"], t.json()["redirected_from"]) == ("CHECK-3", "LAW-3")
    assert e.status_code == 200 and e.json()["epic"]["key"] == "CHECK-E2"
    assert e.json()["redirected_from"] == "LAW-E2"
    assert merged.json()["key"] == "CHECK-4"
    assert missing.status_code == 404


async def test_writes_by_old_key_reach_the_moved_task(repo):
    await seed(repo)
    await moves.apply(repo, await moves.plan(repo, **SPEC), actor="hermes", now=NOW + 60)
    t = await writes.patch_task(repo, key="LAW-3", changes=TaskPatch(goal="Ship the report"), actor="t", now=NOW + 99)
    assert (t["key"], t["goal"]) == ("CHECK-3", "Ship the report")
    e = await writes.patch_epic(repo, key="LAW-E2", changes=writes.EpicPatch(title="Tool App"), actor="t",
                                now=NOW + 99)
    assert (e["key"], e["title"]) == ("CHECK-E2", "Tool App")


async def test_old_keys_are_never_handed_out_again(repo):
    await seed(repo)
    await moves.apply(repo, await moves.plan(repo, **SPEC), actor="hermes", now=NOW + 60)
    t = await writes.create_task(repo, project_key="LAW", body=task_in("New site work"), actor="t", now=NOW + 99)
    e = await writes.create_epic(repo, project_key="LAW", body=EpicIn(title="New", goal="A goal.", waiting_on="agent:coder"), actor="t",
                                 now=NOW + 99)
    assert (t["key"], e["key"]) == ("LAW-7", "LAW-E3")
    # Ingest's own tasks count the moved keys too.
    await gh(repo, "acme/site#9", "Site PR", project_key="LAW", epic_key="LAW-E1")
    made = await repo.first("select t.key from tasks t join items i on i.task_id = t.id "
                            "where i.external_id = 'acme/site#9'")
    assert made["key"] == "LAW-8"


async def test_ingest_follows_an_old_prefix_key(repo):
    await seed(repo)
    await moves.apply(repo, await moves.plan(repo, **SPEC), actor="hermes", now=NOW + 60)
    out = await gh(repo, "acme/site#10", "follow-up", project_key="CHECK", task_key="LAW-3")
    assert (out["linked_task"], out["unknown_task"]) == (1, 0)
    await gh(repo, "acme/site#11", "new piece", project_key="CHECK", epic_key="LAW-E2")
    rows = {r["external_id"]: r for r in await repo.query(
        "select i.external_id, t.key, e.key as epic from items i join tasks t on t.id = i.task_id "
        "left join epics e on e.id = t.epic_id where i.external_id like 'acme/site#1_'")}
    assert rows["acme/site#10"]["key"] == "CHECK-3"
    assert (rows["acme/site#11"]["key"], rows["acme/site#11"]["epic"]) == ("CHECK-6", "CHECK-E2")


async def test_undo_puts_everything_back(repo):
    await seed(repo)
    cols = "id, key, project_id, epic_id, seq, refs"
    tasks = await repo.query(f"select {cols} from tasks order by id")
    epics = await repo.query("select id, key, project_id, seq from epics order by id")
    items = await repo.query("select id, project_id, epic_id, filing, task_id from items order by id")
    decs = await repo.query("select id, project_id from decisions order by id")
    p = await moves.plan(repo, **SPEC)
    await moves.apply(repo, p, actor="hermes", now=NOW + 60)
    await moves.undo(repo, p, actor="hermes", now=NOW + 120)
    assert await repo.query(f"select {cols} from tasks order by id") == tasks
    assert await repo.query("select id, key, project_id, seq from epics order by id") == epics
    assert await repo.query("select id, project_id, epic_id, filing, task_id from items order by id") == items
    assert await repo.query("select id, project_id from decisions order by id") == decs
    assert await repo.query("select * from key_redirects") == []


async def test_apply_twice_is_refused_by_the_guards(repo):
    await seed(repo)
    p = await moves.plan(repo, **SPEC)
    await moves.apply(repo, p, actor="hermes", now=NOW + 60)
    with pytest.raises(writes.Conflict):
        await moves.apply(repo, p, actor="hermes", now=NOW + 120)


# --- the follow-up inside the target project --------------------------------------------------------

async def test_reorganise_makes_an_epic_from_old_keys_and_renames_one(repo):
    await seed(repo)
    await moves.apply(repo, await moves.plan(repo, **SPEC), actor="hermes", now=NOW + 60)
    log = await moves.reorganise(
        repo, project="CHECK",
        new_epics=[{"title": "Order pages", "goal": "Orders in one place.", "waiting_on": "agent:coder", "tasks": ["LAW-1", "LAW-6"]}],
        renames={"CHECK-E1": "Existing work"}, actor="hermes", now=NOW + 90)
    assert log["epics_created"] == ["CHECK-E3"]
    rows = await keyed(repo, "select t.key, e.key as epic from tasks t left join epics e on e.id = t.epic_id")
    assert (rows["CHECK-2"]["epic"], rows["CHECK-5"]["epic"]) == ("CHECK-E3", "CHECK-E3")
    assert (await repo.first("select title from epics where key = 'CHECK-E1'"))["title"] == "Existing work"
    # Run again: the epic is found by title, nothing changes.
    again = await moves.reorganise(
        repo, project="CHECK",
        new_epics=[{"title": "Order pages", "goal": "Orders in one place.", "waiting_on": "agent:coder", "tasks": ["LAW-1", "LAW-6"]}],
        renames={"CHECK-E1": "Existing work"}, actor="hermes", now=NOW + 95)
    assert again["epics_created"] == [] and again["tasks_filed"] == []
