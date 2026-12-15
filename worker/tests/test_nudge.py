"""The nudge (docs/design-task-page-f.md § The nudge, GitHub issue #17): a short note from the task page reaches the
agent that owns the task as a runner-queue message of kind `comment`. It ships switched off: until the Worker var
NUDGE_ENABLED is "true", a comment is refused and every other request answers as before."""
import json
from pathlib import Path
from types import SimpleNamespace

from loopboard import runner_queue as rq
from loopboard.app import get_nudge_enabled
from loopboard.reads import task_detail
from tests.test_auth import access_app, add_token, bearer
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_runner_queue import key_of, orca_task, owner, queue

WRANGLER = Path(__file__).resolve().parents[1] / "wrangler.jsonc"
NOTE = "Use the short copy on the phone."


async def setup(make_app, nudge=True):
    app, repo = access_app(lambda **kw: make_app(nudge_enabled=nudge, **kw))
    return app, repo, await mk_epic(repo)


async def kanban_task(repo, e):
    t = await mk_task(repo, epic_id=e, summary="Card work")
    i = await mk_item(repo, "t_9", epic_id=e, source="kanban", task_id=t)
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    return t


async def ack(c, tok, mid, body, runner="orca"):
    return await c.post(f"/api/runners/{runner}/messages/{mid}/ack", json=body, headers=bearer(tok))


# --- the switch -----------------------------------------------------------------------------------------------------

async def test_comment_refused_while_nudge_off(make_app, client_for):
    for flag in (None, False):
        app, repo, e = await setup(make_app, nudge=flag)
        key = await key_of(repo, await orca_task(repo, e))
        async with client_for(app) as c:
            r = await queue(c, key, {"kind": "comment", "text": NOTE})
            assert (r.status_code, r.json()["detail"]) == (409, "nudge_off"), flag
            # every other kind answers as before the nudge
            assert (await queue(c, key, {"kind": "send_back", "text": "Redo it"})).status_code == 201
            assert (await queue(c, key, {"kind": "revise", "text": "Shorter"})).status_code == 201
        kinds = [m["kind"] for m in await repo.query("select kind from runner_messages order by id")]
        assert kinds == ["send_back", "revise"]
        assert (await repo.first("select count(*) as n from events where kind = 'task.message_queued'"))["n"] == 2


def test_the_switch_reads_the_worker_var():
    def req(value, override=None):
        return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(nudge_enabled=override)),
                               scope={"env": SimpleNamespace(NUDGE_ENABLED=value)} if value is not None else {})
    assert get_nudge_enabled(req("true")) is True
    for off in ("false", "TRUE", "1", "", None):
        assert get_nudge_enabled(req(off)) is False, off
    assert get_nudge_enabled(req("false", override=True)) is True  # tests switch it on directly
    assert '"NUDGE_ENABLED": "false"' in WRANGLER.read_text()  # the public config ships it off


async def test_health_reports_nudge_enabled(make_app, client_for):
    for flag in (True, False, None):
        app, repo, _ = await setup(make_app, nudge=flag)
        human = await add_token(repo, name="me", scopes="read,write,human")
        async with client_for(app) as c:
            for h in (owner(), bearer(human)):
                health = (await c.get("/api/health", headers=h)).json()
                if flag:
                    assert health["nudge_enabled"] is True
                else:  # switched off, health reads exactly as before the nudge
                    assert "nudge_enabled" not in health
                    assert set(health) == {"ok", "principal", "answer_enabled", "obsidian_vault", "obsidian_prefix"}


# --- sending ----------------------------------------------------------------------------------------------------------

async def test_comment_queues_to_the_owning_runner(make_app, client_for):
    app, repo, e = await setup(make_app)
    orca = await key_of(repo, await orca_task(repo, e))
    kanban = await key_of(repo, await kanban_task(repo, e))
    async with client_for(app) as c:
        r = await queue(c, orca, {"kind": "comment", "text": f"  {NOTE}  "})
        assert r.status_code == 201
        m = r.json()
        assert {k: m[k] for k in ("runner", "kind", "target", "task_key", "text", "state", "created_by", "pr")} == {
            "runner": "orca", "kind": "comment", "target": "orca:helper#7", "task_key": orca, "text": NOTE,
            "state": "queued", "created_by": "human:owner@example.com", "pr": None}
        k = (await queue(c, kanban, {"kind": "comment", "text": "Check the empty case."})).json()
        assert (k["runner"], k["target"]) == ("hermes", "kanban:t_9")
    (ev, _) = await repo.query("select payload from events where kind = 'task.message_queued' order by id")
    assert json.loads(ev["payload"]) == {"kind": "comment", "message": m["id"], "runner": "orca",
                                         "target": "orca:helper#7"}


async def test_comment_goes_to_the_agent_even_with_a_pr_waiting_on_review(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await orca_task(repo, e)
    await repo.execute("update tasks set waiting_on = 'human:owner' where id = ?", (t,))
    await mk_item(repo, "o/r#5", epic_id=e, source="github", task_id=t, cat="review", waiting_on="human:owner")
    async with client_for(app) as c:
        m = (await queue(c, await key_of(repo, t), {"kind": "comment", "text": NOTE})).json()
    assert (m["runner"], m["target"], m["pr"]) == ("orca", "orca:helper#7", None)


async def test_a_nudge_with_no_agent_working_is_still_sent(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await mk_task(repo, epic_id=e)
    i = await mk_item(repo, "helper#8", epic_id=e, source="orca", task_id=t, cat="done")
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    async with client_for(app) as c:
        r = await queue(c, await key_of(repo, t), {"kind": "comment", "text": NOTE})
    assert (r.status_code, r.json()["target"]) == (201, "orca:helper#8")  # the runner reopens its own record


async def test_comment_needs_text(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    async with client_for(app) as c:
        assert (await queue(c, key, {"kind": "comment"})).status_code == 422
        assert (await queue(c, key, {"kind": "comment", "text": "   "})).status_code == 422
        assert (await queue(c, key, {"kind": "comment", "text": "x" * (rq.TEXT_MAX + 1)})).status_code == 422
        assert (await queue(c, key, {"kind": "comment", "text": "x" * rq.TEXT_MAX})).status_code == 201
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 1


async def test_comment_on_tracked_only_task_is_refused(make_app, client_for):
    app, repo, e = await setup(make_app)
    paper = await mk_task(repo, epic_id=e)
    p = await mk_item(repo, "ACME-3", epic_id=e, source="paperclip", task_id=paper)
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (p, paper))
    lone = await mk_task(repo, epic_id=e)
    await mk_item(repo, "o/r#6", epic_id=e, source="github", task_id=lone, cat="review")
    async with client_for(app) as c:
        r = await queue(c, await key_of(repo, paper), {"kind": "comment", "text": NOTE})
        assert (r.status_code, r.json()["detail"]) == (409, "tracked_only")
        r = await queue(c, await key_of(repo, lone), {"kind": "comment", "text": NOTE})
        assert (r.status_code, r.json()["detail"]) == (409, "no_runner")
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 0


async def test_agent_token_cannot_comment(make_app, client_for):
    for flag in (True, None):
        app, repo, e = await setup(make_app, nudge=flag)
        key = await key_of(repo, await orca_task(repo, e))
        agent = await add_token(repo, name="agent", scopes="read,write")
        runner = await add_token(repo, name="orca-runner", scopes="runner:orca")
        human = await add_token(repo, name="me", scopes="read,write,human")
        async with client_for(app) as c:
            assert (await queue(c, key, {"kind": "comment", "text": NOTE}, bearer(agent))).status_code == 403
            assert (await queue(c, key, {"kind": "comment", "text": NOTE}, bearer(runner))).status_code == 403
            want = 201 if flag else 409
            assert (await queue(c, key, {"kind": "comment", "text": NOTE}, bearer(human))).status_code == want


# --- the runner's side and the task's activity ----------------------------------------------------------------------

async def test_a_nudge_is_pulled_acked_and_shown_in_the_activity(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await orca_task(repo, e)
    key = await key_of(repo, t)
    tok = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        m = (await queue(c, key, {"kind": "comment", "text": NOTE})).json()
        (pulled,) = (await c.get("/api/runners/orca/messages", headers=bearer(tok))).json()["messages"]
        assert {k: pulled[k] for k in ("id", "kind", "text", "target", "task_key", "task_summary")} == {
            "id": m["id"], "kind": "comment", "text": NOTE, "target": "orca:helper#7", "task_key": key,
            "task_summary": "Ship the thing"}
        assert (await ack(c, tok, m["id"], {"state": "delivered", "evidence": "turn queued"})).status_code == 200
        r = await ack(c, tok, m["id"], {"state": "acted", "evidence": "replied", "reply": "Done: the phone copy is short."})
        assert (r.json()["state"], r.json()["reply"]) == ("acted", "Done: the phone copy is short.")
        page = (await c.get(f"/api/tasks/{key}?activity_limit=10", headers=owner())).json()
    rows = [r for r in page["activity"] if r["type"] == "event" and r["kind"].startswith("task.message_")]
    assert [r["kind"] for r in rows] == ["task.message_acted", "task.message_delivered", "task.message_queued"]
    for r in rows:
        assert r["message"]["kind"] == "comment" and r["message"]["text"] == NOTE


async def test_activity_message_carries_delivery_and_reply(repo):
    e = await mk_epic(repo)
    t = await orca_task(repo, e)
    ins = ("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at, delivered_at, "
           "acted_at, reply) values ('orca', ?, ?, 'orca:helper#7', ?, 'human:o', 10, 20, 30, ?)")
    nudge = await repo.execute(ins, ("comment", t, NOTE, "Done."))
    back = await repo.execute(ins, ("send_back", t, "Redo it", "Redone."))
    for mid, kind in ((nudge, "comment"), (back, "send_back")):
        await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                           "values (10, 'owner@example.com', 'api', 'task', ?, 'task.message_queued', ?)",
                           (t, json.dumps({"kind": kind, "message": mid, "runner": "orca"})))
    key = await key_of(repo, t)
    view = await task_detail(repo, key=key, now=100)
    msgs = {r["message"]["kind"]: r["message"] for r in view["activity"] if r.get("message")}
    assert msgs["comment"] == {"kind": "comment", "text": NOTE, "runner": "orca", "delivered_at": 20, "acted_at": 30,
                               "reply": "Done."}
    assert msgs["send_back"] == {"kind": "send_back", "text": "Redo it"}  # other kinds read exactly as before
