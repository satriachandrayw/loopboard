"""A task with a running Orca worker names the bot that owns it, not the program the worker runs in (loopboard#103).
The connector sends the bot's name now; these tests send what it sent before, then what it sends today."""
from loopboard import reads
from tests.test_auth import NOW, access_app, add_token
from tests.test_ingest import item, line, mk_epic, post
from tests.test_reads import mk_item, mk_task
from tests.test_runner_queue import queue

NOTE = {"kind": "comment", "text": "Use the short copy."}
BUILD = "Build it"


def sent(program=None, *, running=True):
    """One bot's item and its worker, as the connector sent them for a worker in `program`, or as it does today."""
    who = f"agent:{program or 'helper'}"
    item_ = item(external_id="helper#1", project_key="DEMO", own_task=True, status_category="in_progress", owner="agent:helper",
                 waiting_on=who if running else "agent:helper", raw_status="in_progress",
                 next_step=(f"Worker {program} running: {BUILD}" if program else f"Worker running: {BUILD}") if running else None,
                 claims=["orca:helper#1/ctx_a", "orca:helper#1/ctx_b"])
    old = item(external_id="helper#1/ctx_a", project_key="DEMO", title="Plan it", status_category="done", raw_status="completed",
               owner=who, waiting_on=None, progress=[line("report:ctx_a", "Planned.", kind="report", by=who[6:])])
    run = item(external_id="helper#1/ctx_b", project_key="DEMO", title=BUILD, status_category="in_progress", raw_status="working",
               owner=who, waiting_on=who)
    if not running:
        return [item_ | {"claims": None}]
    for i in (item_, run):
        i.update(beat_at=i["last_activity_at"], beat_note=BUILD)
    return [old, run, item_]


async def board(make_app):
    app, repo = access_app(lambda **kw: make_app(nudge_enabled=True, bump_agents={"hermes": "hermes", "claude": "hermes"}, **kw))
    await mk_epic(repo)
    return app, repo, await add_token(repo, name="orca-sync", scopes="ingest", source="orca")


async def page(repo, changes="default"):
    return await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50, changes=changes)


async def route(client_for, app):
    async with client_for(app) as c:
        r = await queue(c, "DEMO-1", NOTE)
    assert r.status_code == 201, r.text
    return r.json()["runner"], r.json()["target"]


def clocks(t):
    return {k: t[k] for k in ("waiting_since", "stalled", "last_activity_at", "status", "flags")}


async def test_a_sync_puts_the_bots_name_on_a_running_task_and_moves_nothing_else(make_app, client_for):
    for program in ("hermes", "claude"):
        app, repo, tok = await board(make_app)
        for _ in range(2):  # the second sync files the worker on the task its item made
            assert (await post(client_for, app, tok, sent(program), source="orca")).status_code == 200
        was = await page(repo)
        assert (was["waiting_on"], was["agent_state"]["agent"]) == (f"agent:{program}", program)
        assert (await post(client_for, app, tok, sent(), source="orca")).status_code == 200
        now = await page(repo)
        assert (now["owner"], now["waiting_on"], now["agent_state"]["agent"]) == ("agent:helper", "agent:helper", "helper")
        assert now["next_hint"] == f"Worker running: {BUILD}"
        assert {i["owner"] for i in now["links"]} == {"agent:helper"}
        assert clocks(now) == clocks(was)
        # The rename is no news: no row of it shows, and the report is signed by the bot.
        assert [r["id"] for r in now["activity"] if r["type"] == "event"] == [r["id"] for r in was["activity"] if r["type"] == "event"]
        assert [r["by"] for r in now["activity"] if r["type"] == "progress"] == ["helper"]
        assert program not in str(now["links"])
        # Once more changes nothing.
        r = await post(client_for, app, tok, sent(), source="orca")
        assert r.json()["updated"] == 0 and (await page(repo, "all"))["activity_total"] == now["activity_total"] + now["sync_hidden"]


async def test_a_task_made_from_an_issue_names_the_bot_while_its_worker_runs(make_app, client_for):
    app, repo, tok = await board(make_app)
    e = (await repo.first("select id from epics"))["id"]
    t = await mk_task(repo, epic_id=e, summary="From an issue", waiting_on="agent:hermes")
    i = await mk_item(repo, "acme/app#3", e, "todo", source="github-issues", waiting_on="agent:hermes", task_id=t)
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    named = [{**x, "task_key": "DEMO-1"} for x in sent()]
    await post(client_for, app, tok, named, source="orca")
    now = await page(repo)
    assert (now["waiting_on"], now["agent_state"]["agent"]) == ("agent:helper", "helper")
    [card] = [c for col in (await reads.board(repo, now=NOW))["columns"] for c in col["cards"]]
    assert card["waiting_on"] == "agent:helper"
    assert (await repo.first("select waiting_on from tasks"))["waiting_on"] == "agent:hermes"  # only shown
    assert await route(client_for, app) == ("orca", "orca:helper#1")
    # A task that waits on him goes on doing so, and the stored waiter is back when the worker ends.
    await repo.execute("update tasks set waiting_on = 'human:owner'")
    assert (await page(repo))["waiting_on"] == "human:owner"
    await repo.execute("update tasks set waiting_on = 'agent:hermes'")
    await repo.execute("update items set status_category = 'done', waiting_on = null where external_id = 'helper#1/ctx_b'")
    assert (await page(repo))["waiting_on"] == "agent:hermes"


async def test_a_note_goes_to_the_item_under_either_name(make_app, client_for):
    for payload in (sent("hermes"), sent("claude"), sent(), sent(running=False)):
        app, repo, tok = await board(make_app)
        await post(client_for, app, tok, payload, source="orca")
        assert await route(client_for, app) == ("orca", "orca:helper#1")


async def test_a_bot_without_a_worker_and_hermes_own_card_read_as_before(make_app, client_for):
    app, repo, tok = await board(make_app)
    await post(client_for, app, tok, sent(running=False), source="orca")
    t = await page(repo)
    assert (t["owner"], t["waiting_on"], t.get("next_hint")) == ("agent:helper", "agent:helper", None)

    app, repo, _ = await board(make_app)
    tok = await add_token(repo, name="kanban-sync", scopes="ingest", source="kanban")
    card = item(external_id="t_1", epic_key="DEMO-E1", status_category="in_progress", raw_status="running", owner="agent:hermes",
                waiting_on="agent:hermes")
    card.update(beat_at=card["last_activity_at"])
    assert (await post(client_for, app, tok, [card], source="kanban")).status_code == 200
    t = await page(repo)
    assert (t["owner"], t["waiting_on"], t["agent_state"]["agent"]) == ("agent:hermes", "agent:hermes", "hermes")
    assert await route(client_for, app) == ("hermes", "kanban:t_1")


async def test_only_a_runs_owner_folds(make_app, client_for):
    """An item that changes hands is news; so is a card that does. A worker's owner is only its item's, said again."""
    app, repo, tok = await board(make_app)
    await post(client_for, app, tok, sent(), source="orca")
    moved = [{**i, "owner": "agent:other"} for i in sent()]
    await post(client_for, app, tok, moved, source="orca")
    rows = [r for r in (await page(repo))["activity"] if r["type"] == "event" and "owner" in (r["payload"] or {})
            and r["kind"] == "item.updated"]
    assert [r["item"]["external_id"] for r in rows] == ["helper#1"]
