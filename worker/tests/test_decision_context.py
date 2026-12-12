"""Decision context: a short note on why a decision is asked, what its options mean and where it came
from (docs/api.md, Decisions). Stored on the decision, taken from ingest, shown by every decision read."""
import json

from tests.test_auth import NOW, add_token, bearer
from tests.test_ingest import post, setup
from tests.test_ingest_decisions import ask_item, decision, devents, seed_project
from tests.test_migration_0004 import seeded_0003
from tests.test_reads import mk_epic, mk_task
from tests.test_reads_decisions import mk_decision

CONTEXT = "Why: the gate is red.\n\n- a) ship now: the fix is small\n- b) wait: CI is slow today"


async def get(client_for, app, h, path):
    async with client_for(app) as c:
        return await c.get(path, headers=h)


async def test_0006_adds_nullable_context_and_keeps_every_decision():
    db, repo = await seeded_0003()
    db.apply_migrations(upto="0005_task_goal_labels.sql")
    await mk_decision(repo, "c-1")
    before = await repo.query("select * from decisions order by id")
    db.apply_migrations(upto="0006_decision_context.sql")
    after = await repo.query("select * from decisions order by id")
    assert len(after) == len(before) == 1
    assert {k: after[0][k] for k in before[0]} == before[0]
    assert (after[0]["context"], after[0]["context_source"], after[0]["context_drafted"]) == (None, None, 0)


async def test_ingest_stores_the_context_with_its_source_and_mark(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={
        "context": f"  {CONTEXT}  ", "context_source": "Thread Ops, 12 Dec 10:41", "context_drafted": True})])
    assert r.status_code == 200 and r.json()["decision_fields_dropped"] == 0
    d = await decision(repo)
    # trimmed at the ends only: the light Markdown keeps its line breaks
    assert (d["context"], d["context_source"], d["context_drafted"]) == (CONTEXT, "Thread Ops, 12 Dec 10:41", 1)


async def test_no_context_stays_empty_never_a_guess(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"context": "   ", "context_source": "x"})])
    d = await decision(repo)
    assert (d["context"], d["context_source"], d["context_drafted"]) == (None, None, 0)


async def test_long_context_and_source_are_cut_and_counted(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={"context": "w" * 1200, "context_source": "s" * 300})])
    assert r.json()["decision_fields_dropped"] == 2
    d = await decision(repo)
    assert (len(d["context"]), len(d["context_source"])) == (1000, 200)


async def test_context_drafted_is_strict(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    r = await post(client_for, app, t, [ask_item(dec={"context": "x", "context_drafted": "yes"})])
    assert r.status_code == 422


async def test_open_decision_takes_a_later_context_and_keeps_it_when_absent(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={})])
    r = await post(client_for, app, t, [ask_item(dec={
        "context": "Drafted.", "context_source": "chat", "context_drafted": True})])
    assert r.json()["decisions_updated"] == 1
    assert (await devents(repo))[-1]["kind"] == "decision.updated"
    d = await decision(repo)
    assert (d["context"], d["context_source"], d["context_drafted"]) == ("Drafted.", "chat", 1)
    await post(client_for, app, t, [ask_item(dec={})])  # an older export without context
    assert (await decision(repo))["context"] == "Drafted."
    await post(client_for, app, t, [ask_item(dec={"context": "Asked."})])  # the agent's own context wins
    d = await decision(repo)
    assert (d["context"], d["context_source"], d["context_drafted"]) == ("Asked.", None, 0)
    n = len(await devents(repo))
    await post(client_for, app, t, [ask_item(dec={"context": "Asked."})])  # identical replay: no event
    assert len(await devents(repo)) == n


async def test_answered_decision_keeps_its_context(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"context": "First."})])
    await post(client_for, app, t, [ask_item(dec={"status": "answered", "answer": "yes", "context": "Later."})])
    assert (await decision(repo))["context"] == "First."


async def test_every_decision_read_shows_the_context(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item("c-1", question="Ship DEMO-1?", waiting_on="human:owner", dec={
        "context": CONTEXT, "context_source": "chat", "context_drafted": True})])
    await post(client_for, app, t, [ask_item("c-2", dec={})])
    h = bearer(await add_token(repo, name="ro", scopes="read"))
    one = (await get(client_for, app, h, "/api/decisions/c-1")).json()
    assert (one["context"], one["context_source"], one["context_drafted"]) == (CONTEXT, "chat", True)
    bare = (await get(client_for, app, h, "/api/decisions/c-2")).json()
    assert (bare["context"], bare["context_source"], bare["context_drafted"]) == (None, None, False)
    log = (await get(client_for, app, h, "/api/projects/DEMO/decisions")).json()["decisions"]
    assert {d["reply_code"]: d["context"] for d in log} == {"c-1": CONTEXT, "c-2": None}
    task = (await get(client_for, app, h, "/api/tasks/DEMO-1")).json()
    assert [d["context"] for d in task["decisions"]] == [CONTEXT]
    rows = (await get(client_for, app, h, "/api/needs-you")).json()
    rows = rows["rows"] if isinstance(rows, dict) else rows
    by_code = {r.get("reply_code"): r for r in rows}
    assert by_code["c-1"]["decision"]["context"] == CONTEXT


async def test_ask_task_page_carries_its_decision_view(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item("c-1", waiting_on="human:owner", dec={"context": CONTEXT})])
    h = bearer(await add_token(repo, name="ro", scopes="read"))
    key = (await repo.first("select key from tasks where reply_code = 'c-1'"))["key"]
    body = (await get(client_for, app, h, f"/api/tasks/{key}")).json()
    assert body["ask"]["reply_code"] == "c-1"
    assert body["ask"]["decision"]["context"] == CONTEXT
    # a task ask with no decision row carries decision None
    e = await mk_epic(repo, key="DEMO-E2")
    tid = await mk_task(repo, epic_id=e)
    await repo.execute("update tasks set question = 'Q?', reply_code = 'free 1', ask_kind = 'decide', "
                       "waiting_on = 'human:me' where id = ?", (tid,))
    k2 = (await repo.first("select key from tasks where id = ?", (tid,)))["key"]
    b2 = (await get(client_for, app, h, f"/api/tasks/{k2}")).json()
    assert b2["ask"] is None or b2["ask"].get("decision") is None


async def test_mcp_list_decisions_carries_the_context(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await seed_project(repo)
    await post(client_for, app, t, [ask_item(dec={"context": CONTEXT})])
    h = bearer(await add_token(repo, name="ro", scopes="read"))
    async with client_for(app) as c:
        r = await c.post("/api/mcp", headers=h, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "list_decisions", "arguments": {"project": "DEMO"}}})
    result = r.json()["result"]["structuredContent"]["result"]
    rows = result["decisions"] if isinstance(result, dict) else result
    assert [d["context"] for d in rows] == [CONTEXT]
    assert json.loads(r.json()["result"]["content"][0]["text"]) == result
    assert NOW  # same clock as the other decision tests
