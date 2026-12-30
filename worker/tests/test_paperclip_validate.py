"""Ask to validate on a Paperclip task, in each project that takes notes (loopboard#111)."""
import asyncio

import pytest

from loopboard import runner_queue as rq
from tests.test_auth import NOW, add_token, bearer
from tests.test_paperclip_notes import ack, comment, paper_task, setup
from tests.test_reads import mk_item
from tests.test_runner_queue import key_of, owner, queue

DONE_WHEN = "- The size guide opens on a phone.\n- Every size has centimetres.\nCheck: open it on the live shop."


def validate(c, key, **more):
    return queue(c, key, {"kind": "validate", **more})


async def pull(c, tok, kind="validate", state="queued"):
    r = await c.get(f"/api/runners/paperclip/messages?state={state}" + (f"&kind={kind}" if kind else ""), headers=bearer(tok))
    assert r.status_code == 200, r.text
    return r.json()["messages"]


async def world(make_app, **kw):
    app, repo, e, tok = await setup(make_app, **kw)
    t = await paper_task(repo, e)
    await repo.execute("update tasks set done_when = ? where id = ?", (DONE_WHEN, t))
    return app, repo, e, tok, t, await key_of(repo, t)


async def test_it_waits_in_the_paperclip_queue_and_only_for_a_script_that_asks(make_app, client_for):
    app, repo, e, tok, t, key = await world(make_app)
    async with client_for(app) as c:
        r = await validate(c, key)
        assert r.status_code == 201 and (r.json()["runner"], r.json()["target"], r.json()["state"]) == ("paperclip", "paperclip:OPS-3", "queued")
        assert await pull(c, tok, kind=None) == []  # the script of before would post it as a note
        (m,) = await pull(c, tok)
        assert (m["kind"], m["project"], m["on_board"], m["task_key"]) == ("validate", "DEMO", True, key)
        assert m["task_criteria"] == ["The size guide opens on a phone.", "Every size has centimetres.", "Check: open it on the live shop."]
        (e_,) = await repo.query("select payload from events where kind = 'task.message_queued'")
        assert '"kind": "validate"' in e_["payload"]


async def test_the_reply_is_on_its_request(make_app, client_for):
    app, repo, e, tok, t, key = await world(make_app)
    async with client_for(app) as c:
        note, ask = (await comment(c, key)).json(), (await validate(c, key)).json()
        await ack(c, tok, ask["id"], state="delivered", link="https://p.example/x#comment-1", source_ref="a/b")
        assert [m["id"] for m in await pull(c, tok, state="delivered")] == [ask["id"]]
        await ack(c, tok, ask["id"], state="acted", reply="1. met: yes", reply_by="Builder")
        by = {m["id"]: m for m in (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()["messages"]}
    assert (by[ask["id"]]["reply"], by[ask["id"]]["state"]) == ("1. met: yes", "acted") and by[note["id"]]["reply"] is None


async def test_a_second_tap_while_one_waits_sends_nothing(make_app, client_for):
    app, repo, e, tok, t, key = await world(make_app)
    async with client_for(app) as c:
        got = await asyncio.gather(*(validate(c, key) for _ in range(3)))
        assert sorted(r.status_code for r in got) == [201, 409, 409]
        assert {r.json()["detail"] for r in got if r.status_code == 409} == {"validate_waits"}
        first = next(r.json() for r in got if r.status_code == 201)
        assert (await repo.first("select count(*) as n from events where kind = 'task.message_queued'"))["n"] == 1
        await ack(c, tok, first["id"], state="delivered")
        await repo.execute("update runner_messages set delivered_at = ?", (NOW - rq.VALIDATE_WATCH + 1,))
        assert (await validate(c, key)).status_code == 409  # sent, and no answer yet
        await repo.execute("update runner_messages set delivered_at = ?", (NOW - rq.VALIDATE_WATCH,))
        second = (await validate(c, key)).json()  # the agent never answered: he may ask again
        await ack(c, tok, second["id"], state="not_sent", reason="agent_paused")
        third = (await validate(c, key)).json()
        await ack(c, tok, third["id"], state="delivered")
        await ack(c, tok, third["id"], state="acted", reply="1. met")
        assert (await validate(c, key)).status_code == 201


async def test_another_issue_and_the_other_queues_are_not_held_up(make_app, client_for):
    app, repo, e, tok, t, key = await world(make_app)
    other = await key_of(repo, await paper_task(repo, e, ext="OPS-4"))
    async with client_for(app) as c:
        assert (await validate(c, key)).status_code == (await validate(c, other)).status_code == 201


@pytest.mark.parametrize("kw, why", [({"notes": None}, "tracked_only"), ({"notes": "SHOP"}, "tracked_only"), ({"nudge": False}, "tracked_only")])
async def test_where_notes_are_off_it_is_refused_as_before(make_app, client_for, kw, why):
    app, repo, e, tok, t, key = await world(make_app, **kw)
    async with client_for(app) as c:
        r = await validate(c, key)
    assert (r.status_code, r.json()["detail"]) == (409, why)


@pytest.mark.parametrize("cat, who, why", [("done", "agent:builder", "issue_done"), ("canceled", "agent:builder", "issue_canceled"), ("in_progress", None, "no_agent")])
async def test_an_issue_that_is_closed_or_nobodys_takes_none(make_app, client_for, cat, who, why):
    app, repo, e, tok = await setup(make_app)
    key = await key_of(repo, await paper_task(repo, e, cat=cat, owner_=who))
    async with client_for(app) as c:
        r = await validate(c, key)
    assert (r.status_code, r.json()["detail"]) == (409, why)


async def test_with_a_pull_request_in_review_the_issue_s_agent_is_asked(make_app, client_for):
    app, repo, e, tok, t, key = await world(make_app)
    await repo.execute("update tasks set waiting_on = 'human:owner' where id = ?", (t,))
    await mk_item(repo, "acme/app#5", epic_id=e, source="github", task_id=t, cat="review", waiting_on="human:owner")
    async with client_for(app) as c:
        assert (await validate(c, key)).json()["runner"] == "paperclip"
        await repo.execute("update items set status_category = 'done' where source = 'paperclip'")
        assert (await validate(c, key)).json()["runner"] == "hermes"  # its issue is closed: the review's runner, as before


async def test_the_queue_hands_out_only_projects_switched_on(make_app, client_for):
    app, repo, e, tok, t, key = await world(make_app, notes="DEMO, SHOP")
    async with client_for(app) as c:
        await validate(c, key)
        await comment(c, key)
        app.state.paperclip_notes = "SHOP"
        for kind in ("validate", "comment"):
            assert await pull(c, tok, kind) == []
        app.state.paperclip_notes = "DEMO"
        assert len(await pull(c, tok)) == len(await pull(c, tok, "comment")) == 1


async def test_other_queues_take_no_kind(make_app, client_for):
    app, repo, *_ = await world(make_app)
    tok = await add_token(repo, name="orca", scopes="runner:orca")
    async with client_for(app) as c:
        assert (await c.get("/api/runners/orca/messages?kind=validate", headers=bearer(tok))).status_code == 422
