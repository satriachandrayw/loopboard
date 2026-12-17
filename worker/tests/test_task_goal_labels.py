import json
from pathlib import Path

import pytest

from loopboard.reads import acceptance_criteria, end_check
from tests.test_task_writes import TASK, mk_task, task_row, world
from tests.test_writes import NOW, req

MIGRATION = Path(__file__).parent.parent / "migrations" / "0005_task_goal_labels.sql"


async def labels_of(repo, key):
    rows = await repo.query("select l.name from task_labels tl join labels l on l.id = tl.label_id "
                            "join tasks t on t.id = tl.task_id where t.key = ? order by l.name", (key,))
    return [r["name"] for r in rows]


async def patch(client_for, app, h, key, body):
    return await req(client_for, app, h, "PATCH", f"/api/tasks/{key}", body)


async def get(client_for, app, h, path):
    return await req(client_for, app, h, "GET", path)


def test_migration_is_expand_only():
    sql = MIGRATION.read_text().lower()
    assert "alter table tasks add column goal text check (goal is null or length(goal) <= 100)" in sql
    assert "create table labels" in sql and "unique (project_id, name)" in sql
    assert "create table task_labels" in sql and "primary key (task_id, label_id)" in sql
    for banned in ("drop ", "rename", "create table tasks", "delete from", "update "):
        assert banned not in sql


async def test_migration_adds_nullable_goal_and_tables(repo):
    cols = {r["name"]: r for r in await repo.query("pragma table_info(tasks)")}
    assert cols["goal"]["notnull"] == 0
    for t in ("labels", "task_labels"):
        assert await repo.first("select name from sqlite_master where name = ?", (t,))


async def test_goal_good_and_stored_stripped(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    r = await mk_task(client_for, app, h, goal="  Ship the thing  ")
    assert r.status_code == 201 and r.json()["goal"] == "Ship the thing"
    r = await mk_task(client_for, app, h, goal="x" * 100)
    assert r.status_code == 201 and len(r.json()["goal"]) == 100
    assert (await mk_task(client_for, app, h)).json()["goal"] is None


@pytest.mark.parametrize("goal", ["", "   ", "x" * 101, 5])
async def test_goal_bad_is_422(make_app, client_for, goal):
    app, repo, h, _ = await world(make_app, client_for)
    assert (await mk_task(client_for, app, h, goal=goal)).status_code == 422
    await mk_task(client_for, app, h)
    assert (await patch(client_for, app, h, "DEMO-1", {"goal": goal})).status_code == 422


async def test_goal_patch_sets_and_null_clears(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h, description="A long description.")
    r = await patch(client_for, app, h, "DEMO-1", {"goal": "Be done"})
    assert r.status_code == 200 and (await task_row(repo, "DEMO-1"))["goal"] == "Be done"
    assert (await task_row(repo, "DEMO-1"))["description"] == "A long description."
    assert (await patch(client_for, app, h, "DEMO-1", {"goal": None})).status_code == 200
    assert (await task_row(repo, "DEMO-1"))["goal"] is None


async def test_labels_good_merged_and_stored(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    r = await mk_task(client_for, app, h, labels=["web", "api", "web", "a-1"])
    assert r.status_code == 201
    assert await labels_of(repo, "DEMO-1") == ["a-1", "api", "web"]
    assert r.json()["labels"] == ["a-1", "api", "web"]


@pytest.mark.parametrize("labels", [["Web"], ["a b"], [""], ["x" * 33], ["a_b"], [1],
                                    [f"l{i}" for i in range(11)], "web", None])
async def test_labels_bad_is_422(make_app, client_for, labels):
    app, repo, h, _ = await world(make_app, client_for)
    assert (await mk_task(client_for, app, h, labels=labels)).status_code == 422
    await mk_task(client_for, app, h, labels=["keep"])
    assert (await patch(client_for, app, h, "DEMO-1", {"labels": labels})).status_code == 422
    assert await labels_of(repo, "DEMO-1") == ["keep"]


async def test_labels_boundary_lengths_ok(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    names = ["x" * 32] + [f"l{i}" for i in range(9)]
    assert (await mk_task(client_for, app, h, labels=names)).status_code == 201


async def test_labels_replace_absent_and_empty(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h, labels=["a", "b"])
    assert (await patch(client_for, app, h, "DEMO-1", {"labels": ["b", "c"]})).json()["labels"] == ["b", "c"]
    assert await labels_of(repo, "DEMO-1") == ["b", "c"]
    r = await patch(client_for, app, h, "DEMO-1", {"summary": "New summary"})
    assert r.json()["labels"] == ["b", "c"]
    assert (await patch(client_for, app, h, "DEMO-1", {"labels": []})).json()["labels"] == []
    assert await labels_of(repo, "DEMO-1") == []
    # the label rows stay; one name is one row per project
    assert (await repo.first("select count(*) as n from labels"))["n"] == 3


async def test_labels_are_scoped_per_project(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h, labels=["web"])
    await mk_task(client_for, app, h, project="SAMPLE", labels=["web"])
    rows = await repo.query("select project_id, name from labels order by project_id")
    assert len(rows) == 2 and rows[0]["project_id"] != rows[1]["project_id"]
    await patch(client_for, app, h, "DEMO-1", {"labels": []})
    assert await labels_of(repo, "SAMPLE-1") == ["web"]
    await mk_task(client_for, app, h, labels=["web"])
    assert (await repo.first("select count(*) as n from labels"))["n"] == 2


async def test_label_change_writes_event_with_labels(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h, labels=["a"])
    await patch(client_for, app, h, "DEMO-1", {"labels": ["b", "a"]})
    ev = (await repo.query("select payload from events where kind = 'task.updated' order by id"))[-1]
    assert json.loads(ev["payload"]) == {"labels": {"from": ["a"], "to": ["a", "b"]}}
    n = len(await repo.query("select id from events"))
    await patch(client_for, app, h, "DEMO-1", {"labels": ["a", "b"]})  # same set: no write
    assert len(await repo.query("select id from events")) == n


async def test_failed_label_write_keeps_old_set(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h, labels=["a"])
    r = await patch(client_for, app, h, "DEMO-1", {"labels": ["b"], "epic_key": "SAMPLE-E1"})
    assert r.status_code == 422
    assert await labels_of(repo, "DEMO-1") == ["a"]


async def test_task_views_carry_new_fields(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h, goal="G", labels=["zeta", "alpha"], priority="high", type="bug",
                  done_when="- first\n* second\n\nthird")
    card = (await get(client_for, app, h, "/api/projects/DEMO/tasks")).json()
    t = next(t for lane in card["lanes"] for col in lane["tasks"].values() for t in col)
    assert t["goal"] == "G" and t["labels"] == ["alpha", "zeta"]
    assert t["priority"] == "high" and t["type"] == "bug"
    assert t["acceptance_criteria"] == ["first", "second", "third"]
    assert t["done_when"] == "- first\n* second\n\nthird"
    d = (await get(client_for, app, h, "/api/tasks/DEMO-1")).json()
    assert d["labels"] == ["alpha", "zeta"] and d["acceptance_criteria"] == t["acceptance_criteria"]
    assert t["end_check"] is None and d["end_check"] is None


def test_acceptance_criteria_split_and_boilerplate():
    assert acceptance_criteria("The linked work is live.") == []
    assert acceptance_criteria("  The linked work is live.  ") == []
    assert acceptance_criteria("One line") == ["One line"]
    assert acceptance_criteria("- a\n  * b  \r\n\n   \n-c\n- ") == ["a", "b", "-c"]
    assert acceptance_criteria("") == []


def test_the_check_line_is_not_a_done_when_outcome():
    # "One check at the end" lives as the labelled last line of done_when; the card shows it as its own row
    assert acceptance_criteria("- a\n- b\nCheck: run the tests") == ["a", "b"]
    assert end_check("- a\n- b\nCheck: run the tests") == "run the tests"
    assert end_check("- a") is None and end_check(None) is None


async def test_activity_paging_and_total(make_app, client_for):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h)
    for i in range(14):
        await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                           "values (?, 'a', 'api', 'task', (select id from tasks where key='DEMO-1'), "
                           "'task.updated', '{}')", (NOW + i + 1,))
    full = (await get(client_for, app, h, "/api/tasks/DEMO-1?activity_limit=50")).json()
    assert full["activity_total"] == 15 and len(full["activity"]) == 15
    first = (await get(client_for, app, h, "/api/tasks/DEMO-1")).json()
    assert len(first["activity"]) == 10 and first["activity_total"] == 15
    second = (await get(client_for, app, h, "/api/tasks/DEMO-1?activity_offset=10")).json()
    assert len(second["activity"]) == 5
    assert first["activity"] + second["activity"] == full["activity"]
    past = (await get(client_for, app, h, "/api/tasks/DEMO-1?activity_offset=99")).json()
    assert past["activity"] == [] and past["activity_total"] == 15


@pytest.mark.parametrize("q", ["activity_limit=0", "activity_limit=51", "activity_offset=-1"])
async def test_activity_paging_bounds_are_422(make_app, client_for, q):
    app, repo, h, _ = await world(make_app, client_for)
    await mk_task(client_for, app, h)
    assert (await get(client_for, app, h, f"/api/tasks/DEMO-1?{q}")).status_code == 422
