"""The bump box (GitHub issue #30, slice 1): a nudge reaches a task that has no runner record.

With the private Worker var BUMP_AGENTS on (a JSON map of agent name -> runner), a task with no Kanban, Hermes-ask or
Orca link takes its runner from its `waiting_on` agent: a name mapped to a runner goes to Hermes with the task itself
as target (`task:<KEY>`); a name mapped to `paperclip`, or one the map lacks, gets no runner and the read says why.
Switched off, everything answers as before (tests/test_bump_off.py).
"""
import json
from pathlib import Path
from types import SimpleNamespace

from loopboard import runner_queue as rq
from loopboard.app import get_bump_agents
from tests.test_auth import access_app, add_token, bearer
from tests.test_bump_off import NOTE, seed
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_runner_queue import key_of, owner, queue
from tests.screen import as_before

WRANGLER = Path(__file__).resolve().parents[1] / "wrangler.jsonc"
AGENTS = {"builder": "hermes", "helper": "orca", "planner": "paperclip"}


def setup(make_app, agents=AGENTS, nudge=True):
    return access_app(lambda **kw: make_app(nudge_enabled=nudge, bump_agents=agents, **kw))


async def read(c, key):
    return (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()


# --- the switch -----------------------------------------------------------------------------------------------------

def test_the_switch_reads_the_worker_var():
    def req(value, override=None):
        return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(bump_agents=override)),
                               scope={"env": SimpleNamespace(BUMP_AGENTS=value)} if value is not None else {})
    assert get_bump_agents(req('{"Builder": "Hermes", "planner": "paperclip"}')) == {
        "builder": "hermes", "planner": "paperclip"}
    assert get_bump_agents(req({"Builder": "hermes"})) == {"builder": "hermes"}  # a var written as a JSON object
    for off in (None, "", "  ", "{}", "[]", "not json", '{"a": 1}', '"hermes"'):
        assert get_bump_agents(req(off)) is None, off
    assert get_bump_agents(req(None, override={"x": "hermes"})) == {"x": "hermes"}  # tests switch it on directly
    assert '"BUMP_AGENTS": ""' in WRANGLER.read_text()  # the public config ships it off


async def test_health_reports_the_switch_only_while_on(make_app, client_for):
    for agents in (AGENTS, None):
        app, repo = setup(make_app, agents)
        async with client_for(app) as c:
            health = (await c.get("/api/health", headers=owner())).json()
        if agents:
            assert health["bump_enabled"] is True
        else:
            assert "bump_enabled" not in health


# --- the read -------------------------------------------------------------------------------------------------------

async def test_an_unlinked_agent_task_goes_to_hermes_as_the_task(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    e = (await repo.first("select id from epics"))["id"]
    orca_named = await key_of(repo, await mk_task(repo, epic_id=e, waiting_on="agent:Helper"))
    async with client_for(app) as c:
        got = await read(c, keys["unlinked"])
        assert got == {"runner": "hermes", "target": f"task:{keys['unlinked']}", "tracked_only": False,
                       "source_url": None, "review": None, "can_send": True, "messages": [],
                       "unlinked": True, "agent": "builder"}
        # Orca has no path for a task with no item: every mapped runner name goes to Hermes.
        o = await read(c, orca_named)
        assert (o["runner"], o["target"], o["unlinked"], o["agent"]) == ("hermes", f"task:{orca_named}", True, "Helper")


async def test_no_runner_agents_say_why_and_show_their_source(make_app, client_for):
    app, repo = setup(make_app)
    e = await mk_epic(repo)
    # waits on a Paperclip agent, with a GitHub PR as its only record
    pc = await mk_task(repo, epic_id=e, waiting_on="agent:planner")
    pr = await mk_item(repo, "acme/app#5", epic_id=e, source="github", task_id=pc, cat="review",
                       waiting_on="agent:planner")
    await repo.execute("update items set url = 'https://github.com/acme/app/pull/5', raw_status = 'open', "
                       "updated_at = 700 where id = ?", (pr,))
    # waits on a name the map lacks, with no record at all
    lone = await mk_task(repo, epic_id=e, waiting_on="agent:ghostbot")
    async with client_for(app) as c:
        got = await read(c, await key_of(repo, pc))
        assert got == {"runner": None, "target": None, "tracked_only": False,
                       "source_url": "https://github.com/acme/app/pull/5", "review": None, "can_send": True,
                       "messages": [], "no_runner": "paperclip", "agent": "planner",
                       "source_status": {"source": "github", "ref": "acme/app#5",
                                         "url": "https://github.com/acme/app/pull/5", "status": "open",
                                         "category": "review", "synced_at": 700}}
        unknown = await read(c, await key_of(repo, lone))
        assert {k: unknown[k] for k in ("runner", "no_runner", "agent", "source_url", "source_status")} == {
            "runner": None, "no_runner": "unknown", "agent": "ghostbot", "source_url": None, "source_status": None}


async def test_a_paperclip_task_carries_its_issue_status(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    await repo.execute("update items set updated_at = 900 where external_id = 'ACME-3'")
    async with client_for(app) as c:
        got = await read(c, keys["paper"])
    assert as_before(got) == {"runner": None, "target": None, "tracked_only": True, "source_url": "https://paper.example/ACME-3",
                   "review": None, "can_send": True, "messages": [], "agent": "planner",
                   "source_status": {"source": "paperclip", "ref": "ACME-3", "url": "https://paper.example/ACME-3",
                                     "status": "in_progress", "category": "in_progress", "synced_at": 900}}


async def test_linked_human_and_closed_tasks_read_as_before(make_app, client_for):
    on, repo_on = setup(make_app)
    off, repo_off = setup(make_app, None)
    for repo in (repo_on, repo_off):
        keys = await seed(repo)
        e = (await repo.first("select id from epics"))["id"]
        # confirmed done: closed for good (one waiting for the owner's confirm still takes a note, issue #36)
        await mk_task(repo, epic_id=e, waiting_on="agent:builder", status="done", confirmed=5)
    done = "DEMO-6"
    async with client_for(on) as a, client_for(off) as b:
        for key in (keys["card"], keys["human"], done):
            assert await read(a, key) == await read(b, key), key


# --- sending --------------------------------------------------------------------------------------------------------

async def test_a_comment_on_an_unlinked_task_queues_for_hermes(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    key = keys["unlinked"]
    async with client_for(app) as c:
        r = await queue(c, key, {"kind": "comment", "text": NOTE})
        assert r.status_code == 201
        m = r.json()
        assert (m["runner"], m["kind"], m["target"], m["state"]) == ("hermes", "comment", f"task:{key}", "queued")
        # only the nudge: every other kind still needs a runner record
        for kind in ("send_back", "revise", "validate", "cancel"):
            r = await queue(c, key, {"kind": kind, "text": "Redo it"})
            assert (r.status_code, r.json()["detail"]) == (409, "no_runner"), kind
        # a Paperclip agent and an unknown name get no runner either
        for name in ("paper", "issue"):
            r = await queue(c, keys[name], {"kind": "comment", "text": NOTE})
            assert r.status_code == 409, name
        after = await read(c, key)
    assert [x["id"] for x in after["messages"]] == [m["id"]]
    (ev,) = await repo.query("select payload from events where kind = 'task.message_queued'")
    assert json.loads(ev["payload"]) == {"kind": "comment", "message": m["id"], "runner": "hermes",
                                         "target": f"task:{key}"}


async def test_the_nudge_switch_still_comes_first(make_app, client_for):
    app, repo = setup(make_app, nudge=None)
    keys = await seed(repo)
    async with client_for(app) as c:
        r = await queue(c, keys["unlinked"], {"kind": "comment", "text": NOTE})
    assert (r.status_code, r.json()["detail"]) == (409, "nudge_off")


async def test_an_agent_token_cannot_bump(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    agent = await add_token(repo, name="agent", scopes="read,write")
    async with client_for(app) as c:
        r = await queue(c, keys["unlinked"], {"kind": "comment", "text": NOTE}, bearer(agent))
    assert r.status_code == 403


# --- the runner's view ----------------------------------------------------------------------------------------------

async def test_the_task_target_view_carries_the_brief(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    key = keys["unlinked"]
    long = "x" * (rq.DESCRIPTION_MAX + 50)
    await repo.execute("update tasks set description = ? where key = ?", (long, key))
    tok = await add_token(repo, name="hermes-runner", scopes="runner:hermes")
    async with client_for(app) as c:
        await queue(c, key, {"kind": "comment", "text": NOTE})
        await queue(c, keys["card"], {"kind": "comment", "text": NOTE})
        pulled = (await c.get("/api/runners/hermes/messages", headers=bearer(tok))).json()["messages"]
    by_target = {m["target"]: m for m in pulled}
    bump = by_target[f"task:{key}"]
    assert bump["task_goal"] == "Short copy."
    assert len(bump["task_description"]) == rq.DESCRIPTION_MAX and bump["task_description"].endswith("…")
    assert bump["task_url"] == f"http://t/#/task/{key}"
    assert bump["task_notes"] == [{"kind": "note", "ref": "designs/copy.md", "title": "Copy", "role": "design"}]
    assert bump["task_criteria"] == ["w"] and bump["task_summary"] == "Fix the copy"
    # a card's message reads exactly as before
    assert not {"task_goal", "task_description", "task_url", "task_notes"} & set(by_target["kanban:t_9"])
