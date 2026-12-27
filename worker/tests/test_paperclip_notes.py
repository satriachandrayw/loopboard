"""Notes to Paperclip (loopboard#72): in the projects PAPERCLIP_NOTES names, a note on a Paperclip task waits in the
`paperclip` queue; the delivery script says what became of it, and the agent's reply is shown and never queued."""
import re
from pathlib import Path

import pytest

from loopboard import runner_queue as rq
from loopboard.app import parse_paperclip_notes
from tests.test_auth import NOW, access_app, add_token, bearer
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_runner_queue import key_of, orca_task, owner, queue
from tests.screen import as_before

ROOT = Path(__file__).resolve().parents[2]
NOTE = "Use the short copy on the phone."
LINK = "https://paper.example/issues/OPS-3#comment-c1"


async def paper_task(repo, e, ext="OPS-3", cat="in_progress", owner_="agent:builder", origin=True):
    t = await mk_task(repo, epic_id=e, summary="Paper work", waiting_on="agent:builder")
    i = await mk_item(repo, ext, epic_id=e, source="paperclip", task_id=t, cat=cat, waiting_on=owner_)
    await repo.execute("update items set url = ?, owner = ? where id = ?", (f"https://paper.example/issues/{ext}", owner_, i))
    if origin:
        await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    return t


async def setup(make_app, notes="DEMO", nudge=True, clock=None):
    app, repo = access_app(lambda **kw: make_app(nudge_enabled=nudge, paperclip_notes=notes,
                                                 **{**kw, **({"clock": clock} if clock else {})}))
    e = await mk_epic(repo)
    return app, repo, e, await add_token(repo, name="notes", scopes="runner:paperclip")


def comment(c, key, text=NOTE):
    return queue(c, key, {"kind": "comment", "text": text})


async def ack(c, tok, mid, runner="paperclip", **body):
    return await c.post(f"/api/runners/{runner}/messages/{mid}/ack", json={"evidence": "x", **body}, headers=bearer(tok))


async def pull(c, tok, state=None):
    r = await c.get("/api/runners/paperclip/messages" + (f"?state={state}" if state else ""), headers=bearer(tok))
    assert r.status_code == 200, r.text
    return r.json()["messages"]


async def queued(make_app, client_for, **kw):
    app, repo, e, tok = await setup(make_app, **kw)
    key = await key_of(repo, await paper_task(repo, e))
    async with client_for(app) as c:
        m = (await comment(c, key)).json()
    return app, repo, tok, key, m


# --- the switch ---------------------------------------------------------------------------------------------------

def test_the_switch_names_projects_and_ships_off():
    assert parse_paperclip_notes("DEMO, SHOP") == {"DEMO", "SHOP"}
    for off in (None, "", "  ", "true", "demo", 1):
        assert parse_paperclip_notes(off) == frozenset(), off
    assert '"PAPERCLIP_NOTES": ""' in (ROOT / "worker" / "wrangler.jsonc").read_text()


@pytest.mark.parametrize("kw, why", [({"notes": None}, "tracked_only"), ({"notes": "SHOP"}, "tracked_only"),
                                     ({"nudge": False}, "nudge_off")])
async def test_switched_off_the_task_reads_and_refuses_as_before(make_app, client_for, kw, why):
    app, repo, e, _ = await setup(make_app, **kw)
    key = await key_of(repo, await paper_task(repo, e))
    async with client_for(app) as c:
        r = await comment(c, key)
        assert (r.status_code, r.json()["detail"]) == (409, why)
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
    if kw.get("nudge", True):
        assert set(as_before(page)) == {"runner", "target", "tracked_only", "source_url", "review", "can_send", "messages"}
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 0


async def test_switched_off_again_the_queue_hands_out_nothing(make_app, client_for):
    app, repo, tok, _, _ = await queued(make_app, client_for)
    async with client_for(app) as c:
        assert len(await pull(c, tok)) == 1
        app.state.paperclip_notes = ""
        assert await pull(c, tok) == [] and await pull(c, tok, "delivered") == []


# --- queueing -----------------------------------------------------------------------------------------------------

async def test_a_note_waits_in_the_paperclip_queue(make_app, client_for):
    app, repo, tok, key, m = await queued(make_app, client_for)
    assert (m["runner"], m["kind"], m["target"], m["text"], m["state"]) == (
        "paperclip", "comment", "paperclip:OPS-3", NOTE, "queued")
    async with client_for(app) as c:
        page = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
        assert page["note"] == {"runner": "paperclip", "target": "paperclip:OPS-3", "ref": "OPS-3", "agent": "builder",
                                "url": "https://paper.example/issues/OPS-3", "closed": None}
        assert (page["runner"], page["tracked_only"]) == (None, True)  # nothing else is sent there
        for kind in ("send_back", "revise", "cancel", "validate"):
            r = await queue(c, key, {"kind": kind, "text": "x"})
            assert (r.status_code, r.json()["detail"]) == (409, "tracked_only"), kind
        (got,) = await pull(c, tok)
        assert got["id"] == m["id"] and got["on_board"] is True
        for runner in rq.RUNNERS:  # the other queues never see it
            other = await add_token(repo, name=runner, scopes=f"runner:{runner}")
            r = await c.get(f"/api/runners/{runner}/messages", headers=bearer(other))
            assert r.json() == {"messages": []}
            assert (await c.get("/api/runners/paperclip/messages", headers=bearer(other))).status_code == 403
            assert (await c.get(f"/api/runners/{runner}/messages", headers=bearer(tok))).status_code == 403


@pytest.mark.parametrize("cat, why", [("done", "issue_done"), ("canceled", "issue_canceled")])
async def test_a_closed_issue_takes_no_note(make_app, client_for, cat, why):
    app, repo, e, _ = await setup(make_app)
    key = await key_of(repo, await paper_task(repo, e, cat=cat))
    async with client_for(app) as c:
        r = await comment(c, key)
        assert (r.status_code, r.json()["detail"]) == (409, why)
        assert (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()["note"]["closed"] == why


async def test_an_approval_is_no_issue_and_an_open_issue_goes_first(make_app, client_for):
    app, repo, e, _ = await setup(make_app)
    only = await paper_task(repo, e, ext="approval:a1")
    both = await paper_task(repo, e, ext="OPS-4", cat="done")
    await mk_item(repo, "OPS-5", epic_id=e, source="paperclip", task_id=both)
    async with client_for(app) as c:
        assert (await comment(c, await key_of(repo, only))).json()["detail"] == "tracked_only"
        assert (await comment(c, await key_of(repo, both))).json()["target"] == "paperclip:OPS-5"


async def test_a_note_whose_issue_left_the_task_is_not_on_the_board(make_app, client_for):
    app, repo, tok, _, _ = await queued(make_app, client_for)
    async with client_for(app) as c:
        await repo.execute("update items set task_id = null")
        assert [m["on_board"] for m in await pull(c, tok)] == [False]


# --- what became of it --------------------------------------------------------------------------------------------

async def test_sent_then_the_reply(make_app, client_for):
    app, repo, tok, key, m = await queued(make_app, client_for)
    async with client_for(app) as c:
        assert (await ack(c, tok, m["id"], state="acted", reply="Early")).json()["state"] == "queued"  # not sent yet
        for _ in range(2):  # reported twice: one event
            r = (await ack(c, tok, m["id"], state="delivered", evidence="comment posted", link=LINK, source_ref="c1")).json()
        assert (r["state"], r["link"], r["source_ref"]) == ("delivered", LINK, "c1")
        assert await pull(c, tok) == []
        assert [x["id"] for x in await pull(c, tok, "delivered")] == [m["id"]]
        assert (await ack(c, tok, m["id"], state="not_sent", reason="agent_paused")).json()["state"] == "delivered"
        r = (await ack(c, tok, m["id"], state="acted", reply="Done.", reply_by="Builder")).json()
        assert (r["state"], r["reply"], r["reply_by"]) == ("acted", "Done.", "Builder")
        assert await pull(c, tok, "delivered") == []
        page = (await c.get(f"/api/tasks/{key}?activity_limit=10", headers=owner())).json()
    rows = [r for r in page["activity"] if r["type"] == "event" and r["kind"].startswith("task.message_")]
    assert [r["kind"] for r in rows] == ["task.message_acted", "task.message_delivered", "task.message_queued"]
    assert rows[0]["payload"]["reply_by"] == "Builder" and rows[1]["payload"]["link"] == LINK
    assert rows[1]["message"]["link"] == LINK
    # nothing read from Paperclip is queued back to it
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 1


async def test_held_says_why_and_writes_no_event(make_app, client_for):
    app, repo, tok, _, m = await queued(make_app, client_for)
    async with client_for(app) as c:
        for _ in range(3):
            r = (await ack(c, tok, m["id"], state="held", reason="paperclip_down")).json()
        assert (r["state"], r["held_reason"], r["held_at"]) == ("queued", "paperclip_down", NOW)
        assert len(await pull(c, tok)) == 1
        r = (await ack(c, tok, m["id"], state="delivered", link=LINK, source_ref="c1")).json()
        assert (r["state"], r["held_reason"]) == ("delivered", None)
    assert [e["kind"] for e in await repo.query("select kind from events where kind like 'task.message_%' order by id")] == [
        "task.message_queued", "task.message_delivered"]


async def test_not_sent_says_why_once(make_app, client_for):
    app, repo, tok, key, m = await queued(make_app, client_for)
    async with client_for(app) as c:
        r = (await ack(c, tok, m["id"], state="not_sent", reason="agent_paused")).json()
        assert (r["state"], r["not_sent_reason"], r["not_sent_at"]) == ("not_sent", "agent_paused", NOW)
        assert (await ack(c, tok, m["id"], state="not_sent", reason="too_old")).json()["not_sent_reason"] == "agent_paused"
        assert await pull(c, tok) == [] and await pull(c, tok, "delivered") == []
        page = (await c.get(f"/api/tasks/{key}?activity_limit=10", headers=owner())).json()
        assert page["last"]["kind"] == "task.message_not_sent" and page["last"]["message"]["not_sent_reason"] == "agent_paused"
        (t,) = (await c.get("/api/epics/DEMO-E1", headers=owner())).json()["tasks"]
    assert t["note"] == {"state": "not_sent", "runner": "paperclip", "at": NOW}


async def test_a_note_over_a_day_old_reads_not_sent_even_when_nothing_reports_it(make_app, client_for):
    now = [NOW]
    app, repo, tok, key, m = await queued(make_app, client_for, clock=lambda: now[0])
    reader = await add_token(repo, name="reader", scopes="read")

    async def state(c):
        (x,) = (await c.get(f"/api/tasks/{key}/messages", headers=bearer(reader))).json()["messages"]
        return x["state"], x["not_sent_reason"], x["held_reason"]
    async with client_for(app) as c:
        now[0] = NOW + rq.NOTE_MAX_AGE
        assert await state(c) == ("queued", None, None)
        await ack(c, tok, m["id"], state="held", reason="unsure")
        now[0] += 1
        assert await state(c) == ("queued", None, "unsure")  # it may be there already
        await ack(c, tok, m["id"], state="held", reason="paperclip_down")
        assert await state(c) == ("not_sent", "too_old", None)
        assert len(await pull(c, tok)) == 1  # the script still settles it
        await ack(c, tok, m["id"], state="delivered", link=LINK, source_ref="c1")  # it had been posted after all
        assert await state(c) == ("delivered", None, None)


async def test_the_ack_checks_its_words_and_the_other_queues_take_none_of_them(make_app, client_for):
    app, repo, e, tok = await setup(make_app)
    key = await key_of(repo, await paper_task(repo, e))
    other = await key_of(repo, await orca_task(repo, e))
    orca = await add_token(repo, name="orca", scopes="runner:orca")
    async with client_for(app) as c:
        m, o = (await comment(c, key)).json(), (await comment(c, other)).json()
        for body in ({"state": "held"}, {"state": "held", "reason": "agent_paused"}, {"state": "not_sent", "reason": "unsure"},
                     {"state": "delivered", "reason": "too_old"}, {"state": "delivered", "link": "javascript:x"}):
            assert (await ack(c, tok, m["id"], **body)).status_code == 422, body
        for body in ({"state": "held", "reason": "unsure"}, {"state": "not_sent", "reason": "too_old"},
                     {"state": "delivered", "link": LINK}, {"state": "acted", "reply": "x", "reply_by": "B"}):
            assert (await ack(c, orca, o["id"], runner="orca", **body)).status_code == 422, body
        r = await c.get("/api/runners/orca/messages?state=delivered", headers=bearer(orca))
        assert r.status_code == 422
        r = (await ack(c, orca, o["id"], runner="orca", state="delivered")).json()
        assert r["state"] == "delivered" and "link" not in r and "held_reason" not in r


def test_the_web_words_every_reason():
    ts = (ROOT / "web" / "src" / "paperNote.ts").read_text()
    for name, want in (("HELD", rq.HELD), ("NOT_SENT", rq.NOT_SENT)):
        block = re.search(rf"export const {name}: .*?= \{{\n(.*?)\n\}}", ts, re.S).group(1)
        assert set(re.findall(r"^  (\w+):", block, re.M)) == set(want)
    assert f"NOTE_MAX_AGE = {rq.NOTE_MAX_AGE // 3600} * 3600" in ts
