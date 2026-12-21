"""A task waiting for the owner's Confirm done takes a note to its agent (GitHub issue #36).

An agent's done on a task with no live link waits for the owner's confirm (derive's `awaiting_confirmation`); its
stored status is `done`, so before this the bump box treated it as closed and the owner could only confirm. With the
nudge and the bump box on, such a task reads as open for a note: with no agent record the note goes to Hermes as the
task itself; with a record (a canceled card), today's nudge path; an agent no runner reaches gets no runner and why.
Switched off, everything answers as on `main` (tests/test_confirm_note_off.py).
"""
from loopboard import runner_queue as rq
from tests.test_auth import access_app, add_token, bearer
from tests.test_confirm_note_off import AGENTS, NOTE, seed
from tests.test_runner_queue import owner, queue


def setup(make_app, nudge=True, agents=AGENTS):
    return access_app(lambda **kw: make_app(nudge_enabled=nudge, bump_agents=agents, **kw))


async def read(c, key):
    return (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()


def task(status="done", confirmed=None, over=None, waiting_on="agent:builder"):
    return {"id": 1, "key": "DEMO-1", "origin_item_id": None, "merged_into": None, "waiting_on": waiting_on,
            "status": status, "done_confirmed_at": confirmed, "done_over_links_at": over}


def link(cat, filing="epic"):
    return {"id": 9, "source": "kanban", "external_id": "t_9", "status_category": cat, "filing": filing,
            "last_activity_at": 1}


# --- the rule -------------------------------------------------------------------------------------------------------

def test_awaits_confirm_follows_derive():
    assert rq.awaits_confirm(task(), [])
    assert rq.awaits_confirm(task(), [link("canceled")])  # a canceled card is no live link
    assert rq.awaits_confirm(task(), [link("done", filing="ignored")])
    assert not rq.awaits_confirm(task(confirmed=5), [])  # confirmed: closed for good
    assert not rq.awaits_confirm(task(status="in_progress"), [])
    assert not rq.awaits_confirm(task(status="canceled"), [])
    assert not rq.awaits_confirm(task(), [link("done")])  # a live link decides: done, nothing to confirm
    assert not rq.awaits_confirm({**task(), "merged_into": 3}, [])


def test_bump_of_opens_only_for_a_task_awaiting_confirm():
    agents = {"builder": "hermes"}
    assert rq.bump_of(task(), agents) is None  # stored done: closed, as before
    b = rq.bump_of(task(), agents, awaiting=True)
    assert (b["runner"], b["target"]) == ("hermes", "task:DEMO-1")
    assert rq.bump_of(task(), None, awaiting=True) is None  # switched off
    # waits on no agent (issue #36, R2 a): the box shows disabled with why, so the read says no agent is named
    assert rq.bump_of(task(waiting_on="human:o"), agents, awaiting=True) == {
        "runner": None, "target": None, "no_runner": "no_agent", "agent": None}
    assert rq.bump_of(task(waiting_on="human:o"), agents) is None  # stored done, not awaiting: closed, as before
    assert rq.bump_of(task(status="in_progress", waiting_on="human:o"), agents) is None  # open, waits on him: no box
    assert rq.bump_of(task(waiting_on="human:o"), None, awaiting=True) is None  # switched off


# --- the read -------------------------------------------------------------------------------------------------------

async def test_each_task_awaiting_confirm_reads_who_its_note_reaches(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    async with client_for(app) as c:
        got = {name: await read(c, key) for name, key in keys.items()}
    u = got["unlinked"]
    assert (u["runner"], u["target"], u["unlinked"], u["agent"]) == ("hermes", f"task:{keys['unlinked']}", True,
                                                                     "builder")
    # a record, even a canceled one: today's nudge path (Hermes reopens its card)
    assert (got["card"]["runner"], got["card"]["target"]) == ("hermes", "kanban:t_9")
    assert "unlinked" not in got["card"]
    # no runner carries a note: the read says why, so the page says where to tell the agent
    assert (got["paper"]["runner"], got["paper"]["no_runner"]) == (None, "paperclip")
    assert (got["ghost"]["runner"], got["ghost"]["no_runner"]) == (None, "unknown")
    # waits for his confirm with no agent named: no runner, and why (the page shows the box disabled)
    h = got["human"]
    assert (h["runner"], h["target"], h["no_runner"], h["agent"]) == (None, None, "no_agent", None)
    # confirmed: closed, nothing to send
    assert got["confirmed"]["runner"] is None and "no_runner" not in got["confirmed"]


# --- sending --------------------------------------------------------------------------------------------------------

async def test_a_note_on_a_task_awaiting_confirm_queues_for_its_runner(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    runner = await add_token(repo, name="hermes-runner", scopes="runner:hermes")
    async with client_for(app) as c:
        r = await queue(c, keys["unlinked"], {"kind": "comment", "text": NOTE})
        assert r.status_code == 201
        m = r.json()
        assert (m["runner"], m["kind"], m["target"], m["state"]) == (
            "hermes", "comment", f"task:{keys['unlinked']}", "queued")
        assert m["task_url"].endswith(f"/#/task/{keys['unlinked']}")  # the runner gets the brief, as for a bump
        r = await queue(c, keys["card"], {"kind": "comment", "text": NOTE})
        assert (r.status_code, r.json()["target"]) == (201, "kanban:t_9")
        for name, why in (("paper", "no_runner"), ("ghost", "no_runner"), ("human", "no_runner"),
                          ("confirmed", "no_runner")):
            r = await queue(c, keys[name], {"kind": "comment", "text": NOTE})
            assert (r.status_code, r.json()["detail"]) == (409, why), name
        # the runner pulls both notes
        pulled = (await c.get("/api/runners/hermes/messages", headers=bearer(runner))).json()["messages"]
        assert [p["target"] for p in pulled] == [f"task:{keys['unlinked']}", "kanban:t_9"]


async def test_with_the_nudge_off_the_bump_read_of_a_task_awaiting_confirm_is_as_before(make_app, client_for):
    off, repo = setup(make_app, nudge=None)
    keys = await seed(repo)
    async with client_for(off) as c:
        got = await read(c, keys["unlinked"])
    assert got["runner"] is None and "unlinked" not in got


# --- after the note: whose turn -------------------------------------------------------------------------------------

async def task_read(c, key):
    return (await c.get(f"/api/tasks/{key}", headers=owner())).json()


async def needs_you(c):
    return [r["ref"] for r in (await c.get("/api/needs-you", headers=owner())).json()]


async def test_a_note_hands_the_task_back_to_its_agent_until_it_reports_done_again(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    key = keys["unlinked"]
    runner = await add_token(repo, name="hermes-runner", scopes="runner:hermes")
    agent = await add_token(repo, name="builder", scopes="read,write")
    async with client_for(app) as c:
        before = await task_read(c, key)
        assert (before["status"], before["flags"]) == ("review", ["awaiting_confirmation"])
        assert key in await needs_you(c)
        m = (await queue(c, key, {"kind": "comment", "text": NOTE})).json()
        # no longer his turn: in progress, waiting on its agent, gone from Needs you
        t = await task_read(c, key)
        assert (t["status"], t["waiting_on"], t["waits_on_you"]) == ("in_progress", "agent:builder", False)
        assert "awaiting_confirmation" not in t["flags"] and t["ask"] is None
        assert key not in await needs_you(c)
        kinds = [r["kind"] for r in t["activity"]]
        assert kinds[:2] == ["task.message_queued", "task.status_changed"]  # the note is the newest row
        status = t["activity"][1]["payload"]
        assert (status["from"], status["to"], status["reason"]) == ("done", "in_progress", rq.REOPEN_REASON)
        assert status["note"] == m["id"] and "message" not in t["activity"][1]  # a status row, not a second nudge row
        assert t["activity"][0]["message"]["text"] == NOTE
        assert t["last"]["kind"] == "task.message_queued"
        # the runner delivers it and acts on it: the activity shows both
        for state in ("delivered", "acted"):
            r = await c.post(f"/api/runners/hermes/messages/{m['id']}/ack", headers=bearer(runner),
                             json={"state": state, "evidence": f"{state} in the bump thread"})
            assert r.status_code == 200, r.text
        t = await task_read(c, key)
        assert [r["kind"] for r in t["activity"]][:3] == [
            "task.message_acted", "task.message_delivered", "task.message_queued"]
        assert t["status"] == "in_progress" and key not in await needs_you(c)
        # the agent reports done again: the confirm is back
        r = await c.post(f"/api/tasks/{key}/status", json={"status": "done"}, headers=bearer(agent))
        assert r.status_code == 200, r.text
        t = await task_read(c, key)
        assert (t["status"], t["flags"]) == ("review", ["awaiting_confirmation"])
        assert key in await needs_you(c)


async def test_a_note_through_a_canceled_card_hands_the_task_back_too(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    async with client_for(app) as c:
        assert (await queue(c, keys["card"], {"kind": "comment", "text": NOTE})).status_code == 201
        t = await task_read(c, keys["card"])
        assert (t["status"], t["waiting_on"]) == ("in_progress", "agent:builder")
        assert keys["card"] not in await needs_you(c)


async def test_a_second_note_changes_the_status_once(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    key = keys["unlinked"]
    async with client_for(app) as c:
        await queue(c, key, {"kind": "comment", "text": NOTE})
        r = await queue(c, key, {"kind": "comment", "text": "Also the error copy."})
        assert (r.status_code, r.json()["target"]) == (201, f"task:{key}")  # an open task: the bump path still
        t = await task_read(c, key)
    assert [r["kind"] for r in t["activity"]].count("task.status_changed") == 1


async def test_the_epic_follows_the_task_back_to_in_progress(make_app, client_for):
    app, repo = setup(make_app)
    keys = await seed(repo)
    async with client_for(app) as c:
        for name in ("unlinked", "card"):
            await queue(c, keys[name], {"kind": "comment", "text": NOTE})
        epic = (await c.get("/api/epics/DEMO-E1", headers=owner())).json()["epic"]
    assert epic["column"] == "in_progress"
    # the stored column the board sorts by follows too
    assert (await repo.first("select board_column from epics where key = 'DEMO-E1'"))["board_column"] == "in_progress"

