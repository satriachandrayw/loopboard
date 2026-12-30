"""Own-task items keep their task's waiter and link the decisions they name
(docs/design-lifecycle-connectors.md, Part 1)."""
import json

from tests.test_auth import add_token, bearer
from tests.test_ingest import T1, T2, mk_epic, post, setup
from tests.test_ingest_decisions import ask_item, decision, devents
from tests.test_ingest_own_task import orca, task_of


async def two_sources(make_app, client_for):
    app, repo, asks = await setup(make_app, client_for)  # kanban-bound token posts the asks
    await mk_epic(repo)  # project DEMO
    o = await add_token(repo, name="orca", scopes="ingest", source="orca")
    return app, repo, asks, o


async def task_events(repo):
    return await repo.query("select * from events where subject_type = 'task' and kind = 'task.updated' order by id")


async def test_task_waiting_on_follows_its_open_origin_item(make_app, client_for):
    app, repo, _, o = await two_sources(make_app, client_for)
    await post(client_for, app, o, [orca(waiting_on="agent:helper")], source="orca")
    assert (await task_of(repo, "helper#1"))["waiting_on"] == "agent:helper"
    await post(client_for, app, o, [orca(waiting_on="human:owner", status_category="blocked",
                                         blocked_reason="needs_input", last_activity_at=T2)], source="orca")
    assert (await task_of(repo, "helper#1"))["waiting_on"] == "human:owner"
    (e,) = await task_events(repo)
    assert json.loads(e["payload"]) == {"waiting_on": {"from": "agent:helper", "to": "human:owner"}}
    await post(client_for, app, o, [orca(waiting_on="human:owner", status_category="blocked",
                                         blocked_reason="needs_input", last_activity_at=T2)], source="orca")
    assert len(await task_events(repo)) == 1  # unchanged: no second event
    await post(client_for, app, o, [orca(waiting_on=None, status_category="done",
                                         last_activity_at="2026-11-12T11:00:00+07:00")], source="orca")
    assert (await task_of(repo, "helper#1"))["waiting_on"] == "human:owner"


async def test_a_waiter_set_by_hand_stands_until_the_item_changes(make_app, client_for):
    app, repo, _, o = await two_sources(make_app, client_for)
    await post(client_for, app, o, [orca(waiting_on="human:owner")], source="orca")
    key = (await task_of(repo, "helper#1"))["key"]
    await repo.execute("update tasks set waiting_on = 'agent:hermes' where key = ?", (key,))
    await post(client_for, app, o, [orca(waiting_on="human:owner", last_activity_at=T2)], source="orca")
    assert (await task_of(repo, "helper#1"))["waiting_on"] == "agent:hermes"
    await post(client_for, app, o, [orca(waiting_on="agent:pinot", last_activity_at=T2)], source="orca")
    assert (await task_of(repo, "helper#1"))["waiting_on"] == "agent:pinot"


async def test_waiting_on_follows_only_the_origin_item(make_app, client_for):
    app, repo, _, o = await two_sources(make_app, client_for)
    from tests.test_reads import mk_task
    await mk_task(repo, epic_id=1, waiting_on="agent:a")  # DEMO-1, made by hand
    await post(client_for, app, o, [orca(task_key="DEMO-1", waiting_on="human:owner")], source="orca")
    assert (await task_of(repo, "helper#1"))["waiting_on"] == "agent:a"


async def test_unsorted_decision_links_to_the_item_task(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-7", project_key=None, status_category="done", waiting_on=None,
                                                dec={"status": "answered", "answer": "a"})])
    d0 = await decision(repo, "D-7")
    assert (d0["project_id"], d0["link_how"]) == (None, "none")
    r = await post(client_for, app, o, [orca(decision_codes=["D-7"])], source="orca")
    assert r.json()["decisions_linked"] == 1
    d = await decision(repo, "D-7")
    task = await task_of(repo, "helper#1")
    assert (d["task_id"], d["project_id"], d["link_how"]) == (task["id"], task["project_id"], "task")
    assert d["seq"] > d0["seq"]
    (e,) = await devents(repo, "decision.linked")
    p = json.loads(e["payload"])
    assert p["why"] == "named by orca:helper#1" and p["to"] == {"project": "DEMO", "task": "DEMO-1", "link_how": "task"}
    assert p["from"] == {"project": None, "task": None, "link_how": "none"}
    r = await post(client_for, app, o, [orca(decision_codes=["D-7"])], source="orca")
    assert r.json()["decisions_linked"] == 0 and len(await devents(repo, "decision.linked")) == 1


async def test_same_project_decision_links(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-7", dec={})])
    await repo.execute("update decisions set task_id = null, link_how = 'manual'")
    r = await post(client_for, app, o, [orca(decision_codes=["D-7"])], source="orca")
    assert r.json()["decisions_linked"] == 0  # a person filed it to its project, or undid a link
    await repo.execute("update decisions set link_how = 'project'")
    r = await post(client_for, app, o, [orca(decision_codes=["D-7"])], source="orca")
    assert r.json()["decisions_linked"] == 1
    assert (await decision(repo, "D-7"))["task_id"] == (await task_of(repo, "helper#1"))["id"]


async def test_default_project_decision_moves(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await post(client_for, app, asks, [ask_item("D-8", project_key="OTHER", dec={})])
    await repo.execute("update decisions set task_id = null")  # the ask's own task aside: project-only
    assert (await decision(repo, "D-8"))["link_how"] == "project"
    r = await post(client_for, app, o, [orca(decision_codes=["D-8"])], source="orca")
    assert r.json()["decisions_linked"] == 1
    d = await decision(repo, "D-8")
    assert (d["task_id"], d["project_id"]) == ((await task_of(repo, "helper#1"))["id"],
                                               (await repo.first("select id from projects where key='DEMO'"))["id"])
    (e,) = await devents(repo, "decision.linked")
    assert json.loads(e["payload"])["from"]["project"] == "OTHER"


async def test_decision_in_other_project_is_refused(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await post(client_for, app, asks, [ask_item("D-8", project_key="OTHER", dec={})])
    await repo.execute("update decisions set task_id = null, link_how = 'none'")
    r = await post(client_for, app, o, [orca(decision_codes=["D-8", "D-404"])], source="orca")
    assert (r.json()["decisions_linked"], r.json()["decision_link_refused"]) == (0, 1)
    assert (await decision(repo, "D-8"))["task_id"] is None
    assert await devents(repo, "decision.linked") == []


async def test_decision_already_on_a_task_is_left(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-7", dec={})])
    await repo.execute("update decisions set task_id = (select min(id) from tasks), link_how = 'task'")
    before = await decision(repo, "D-7")
    r = await post(client_for, app, o, [orca(decision_codes=["D-7"])], source="orca")
    assert (r.json()["decisions_linked"], r.json()["decision_link_refused"]) == (0, 0)
    assert (await decision(repo, "D-7"))["task_id"] == before["task_id"]


async def test_orca_task_adds_no_needs_you_row(make_app, client_for):
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-9", dec={}, waiting_on="human:owner")])
    await post(client_for, app, o, [orca(status_category="blocked", blocked_reason="needs_input",
                                         waiting_on="human:owner", decision_codes=["D-9"])], source="orca")
    read = await add_token(repo, name="reader", scopes="read")
    async with client_for(app) as c:
        r = await c.get("/api/needs-you", headers=bearer(read))
    rows = r.json()["rows"] if isinstance(r.json(), dict) else r.json()
    assert [x["reply_code"] for x in rows] == ["D-9"]
    assert (await task_of(repo, "helper#1"))["last_activity_at"] is not None
    assert T1  # the fixtures' activity time
