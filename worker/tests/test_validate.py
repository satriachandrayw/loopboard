"""Ask to validate and Confirm done on linked tasks (GitHub issue #6, docs/design-runner-queue.md "Validate").

The owner asks the task's owning agent to check each done-when outcome and the one check at the end; the runner delivers it as one turn and
acks it acted with the agent's reply, which the task page shows. A human may confirm a linked task done: from then on
its status is done whatever its links say.
"""
import json
import sqlite3

import pytest

from loopboard import runner_queue as rq
from loopboard.derive import derive_task
from tests.test_auth import add_token, bearer
from tests.test_migration_0002 import seeded_0001
from tests.test_reads import mk_item, mk_task
from tests.test_runner_queue import key_of, orca_task, owner, queue, setup

REPLY = ("1. The page shows the button: met (web/src/screens/TaskDetail.tsx, vitest green).\n"
         "2. The reply shows on the task: can't tell (no live deploy yet).")


async def ack(c, tok, mid, body, runner="orca"):
    return await c.post(f"/api/runners/{runner}/messages/{mid}/ack", json=body, headers=bearer(tok))


# --- the owner asks to validate ------------------------------------------------------------------------------------

async def test_validate_needs_no_text_and_goes_to_the_owning_runner(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    async with client_for(app) as c:
        r = await queue(c, key, {"kind": "validate"})
        assert r.status_code == 201
        m = r.json()
        assert {k: m[k] for k in ("runner", "kind", "target", "text", "state", "reply")} == {
            "runner": "orca", "kind": "validate", "target": "orca:helper#7", "text": None, "state": "queued",
            "reply": None}
        noted = (await queue(c, key, {"kind": "validate", "text": " Check the phone width too. "})).json()
    assert noted["text"] == "Check the phone width too."
    (ev, _) = await repo.query("select payload from events where kind = 'task.message_queued' order by id")
    assert json.loads(ev["payload"])["kind"] == "validate"


async def test_the_pulled_message_carries_the_tasks_acceptance_criteria(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await orca_task(repo, e)
    await repo.execute("update tasks set done_when = ? where id = ?",
                       ("- The page shows the button\n- The reply shows on the task\n", t))
    tok = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        await queue(c, await key_of(repo, t), {"kind": "validate"})
        (m,) = (await c.get("/api/runners/orca/messages", headers=bearer(tok))).json()["messages"]
    assert m["task_criteria"] == ["The page shows the button", "The reply shows on the task"]


async def test_the_pulled_message_ends_with_the_tasks_one_check(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await orca_task(repo, e)
    await repo.execute("update tasks set done_when = ? where id = ?",
                       ("- The page shows the button\nCheck: open the page on a phone", t))
    tok = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        await queue(c, await key_of(repo, t), {"kind": "validate"})
        (m,) = (await c.get("/api/runners/orca/messages", headers=bearer(tok))).json()["messages"]
    assert m["task_criteria"] == ["The page shows the button", "Check: open the page on a phone"]


async def test_validate_on_a_paperclip_pr_goes_to_hermes_and_is_refused_without_an_agent(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await mk_task(repo, epic_id=e, waiting_on="human:owner")
    p = await mk_item(repo, "ACME-3", epic_id=e, source="paperclip", task_id=t)
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (p, t))
    await mk_item(repo, "o/r#5", epic_id=e, source="github", task_id=t, cat="review", waiting_on="human:owner")
    lone = await mk_task(repo, epic_id=e)
    await mk_item(repo, "o/r#6", epic_id=e, source="github", task_id=lone, cat="review")
    async with client_for(app) as c:
        m = (await queue(c, await key_of(repo, t), {"kind": "validate"})).json()
        assert (m["runner"], m["target"], m["pr"], m["relay"]) == ("hermes", "github:o/r#5", "github:o/r#5",
                                                                   "paperclip:ACME-3")
        r = await queue(c, await key_of(repo, lone), {"kind": "validate"})
        assert (r.status_code, r.json()["detail"]) == (409, "no_runner")


async def test_an_agent_cannot_ask_to_validate(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    agent = await add_token(repo, name="agent", scopes="read,write")
    async with client_for(app) as c:
        assert (await queue(c, key, {"kind": "validate"}, bearer(agent))).status_code == 403


# --- the agent's reply ---------------------------------------------------------------------------------------------

async def test_the_acted_ack_carries_the_agents_reply_onto_the_task(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    tok = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        m = (await queue(c, key, {"kind": "validate"})).json()
        assert (await ack(c, tok, m["id"], {"state": "delivered", "evidence": "turn queued", "reply": "x"})
                ).status_code == 422  # a reply comes with acted only
        assert (await ack(c, tok, m["id"], {"state": "acted", "evidence": "ok", "reply": "x" * (rq.REPLY_MAX + 1)})
                ).status_code == 422
        r = await ack(c, tok, m["id"], {"state": "acted", "evidence": "validation posted",
                                        "reply": f"  {REPLY}\r\n\n"})
        assert r.status_code == 200
        assert (r.json()["state"], r.json()["reply"]) == ("acted", REPLY)  # line breaks kept, ends trimmed
        again = await ack(c, tok, m["id"], {"state": "acted", "evidence": "again", "reply": "a second reply"})
        assert again.json()["reply"] == REPLY  # the first reply stands
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
    assert page["messages"][0]["reply"] == REPLY
    (ev,) = await repo.query("select payload from events where kind = 'task.message_acted'")
    assert json.loads(ev["payload"]) == {"message": m["id"], "evidence": "validation posted", "reply": REPLY}


async def test_an_acted_ack_without_a_reply_is_unchanged(make_app, client_for):
    app, repo, e = await setup(make_app)
    key = await key_of(repo, await orca_task(repo, e))
    tok = await add_token(repo, name="orca-runner", scopes="runner:orca")
    async with client_for(app) as c:
        m = (await queue(c, key, {"kind": "cancel"})).json()
        out = (await ack(c, tok, m["id"], {"state": "acted", "evidence": "item canceled"})).json()
    assert out["reply"] is None
    (ev,) = await repo.query("select payload from events where kind = 'task.message_acted'")
    assert json.loads(ev["payload"]) == {"message": m["id"], "evidence": "item canceled"}


# --- confirm done on a linked task ---------------------------------------------------------------------------------

def test_a_human_confirmation_wins_over_open_links():
    task = {"status": "done", "done_confirmed_at": 5, "done_over_links_at": 5, "waiting_on": None,
            "origin_item_id": 1}
    items = [{"id": 1, "status_category": "in_progress", "filing": "epic"}]
    d = derive_task(task, items)
    assert (d.status, d.reason, d.linked) == ("done", "Confirmed done by a human", True)
    # done with a confirmation stamp alone (a decided ask's mirror task) still follows its links
    assert derive_task({**task, "done_over_links_at": None}, items).status == "in_progress"


async def test_a_human_confirms_a_linked_task_done(make_app, client_for):
    app, repo, e = await setup(make_app)
    t = await orca_task(repo, e)
    key = await key_of(repo, t)
    agent = await add_token(repo, name="agent", scopes="read,write")
    async with client_for(app) as c:
        assert (await c.get(f"/api/tasks/{key}", headers=owner())).json()["status"] == "in_progress"
        r = await c.post(f"/api/tasks/{key}/confirm-done", json={}, headers=bearer(agent))
        assert r.status_code == 403
        r = await c.post(f"/api/tasks/{key}/confirm-done", json={}, headers=owner())
        assert r.status_code == 200
        v = r.json()
        assert (v["status"], v["reason"], v["flags"]) == ("done", "Confirmed done by a human", [])
        assert (await c.post(f"/api/tasks/{key}/confirm-done", json={}, headers=owner())).status_code == 422
        epic = (await c.get("/api/epics/DEMO-E1", headers=owner())).json()["epic"]
    assert epic["progress"] == {"done": 1, "total": 1}
    row = await repo.first("select status, done_confirmed_at, done_over_links_at from tasks where id = ?", (t,))
    assert row["status"] == "done" and row["done_confirmed_at"] and row["done_over_links_at"]
    (ev,) = await repo.query("select payload from events where kind = 'task.done_confirmed'")
    assert json.loads(ev["payload"])["over_links"] is True


async def test_confirm_done_refuses_a_linked_task_that_is_done_or_canceled(make_app, client_for):
    app, repo, e = await setup(make_app)
    done = await mk_task(repo, epic_id=e)
    await mk_item(repo, "t_done", epic_id=e, task_id=done, cat="done")
    gone = await mk_task(repo, epic_id=e, status="canceled")
    await mk_item(repo, "t_gone", epic_id=e, task_id=gone)
    async with client_for(app) as c:
        for t in (done, gone):
            r = await c.post(f"/api/tasks/{await key_of(repo, t)}/confirm-done", json={}, headers=owner())
            assert r.status_code == 422, t


# --- migration 0012 ------------------------------------------------------------------------------------------------

async def test_0012_keeps_queued_messages_and_accepts_validate():
    db, repo = await seeded_0001()
    db.apply_migrations(upto="0011_runner_queue.sql")
    tid = (await repo.first("select id from tasks"))["id"]
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at, "
                       "delivered_at, delivered_evidence) values ('orca', 'revise', ?, 'orca:helper#7', 'redo', "
                       "'human:o', 1, 2, 'queued')", (tid,))
    before = await repo.query("select * from runner_messages")
    tasks_before = await repo.query("select * from tasks order by id")
    db.apply_migrations(upto="0012_validate.sql")
    after = await repo.query("select * from runner_messages")
    assert [{k: v for k, v in r.items() if k != "reply"} for r in after] == before
    assert all(r["reply"] is None for r in after)
    assert [{k: v for k, v in r.items() if k != "done_over_links_at"}
            for r in await repo.query("select * from tasks order by id")] == tasks_before
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, created_by, created_at) "
                       "values ('hermes', 'validate', ?, 'kanban:t_1', 'human:o', 3)", (tid,))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("insert into runner_messages(runner, kind, target, created_by, created_at) "
                           "values ('hermes', 'review', 'kanban:t_1', 'human:o', 3)")
    mid = (await repo.first("select max(id) as n from runner_messages"))["n"]
    assert mid == before[0]["id"] + 1  # the id sequence carries on
