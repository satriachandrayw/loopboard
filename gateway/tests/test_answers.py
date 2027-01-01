"""His answer to a gateway source's question, from the button to the connector and back, through the board's own routes and the
gateway's own store. A made-up connector collects and reports."""
import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest

from loopboard import source_answers
from loopboard.app import build_app
from loopboard.auth import hash_token
from loopboard_gateway import commands
from loopboard_gateway.pass_on import BoardDown, tell
from loopboard_gateway.source import Refused
from tests.world import DAY, MINUTE

COLOURS = [{"id": "a", "label": "Blue", "note": "Calm."}, {"id": "b", "label": "Red"}]
ONE = {"version": "v1", "type": "questions", "questions": [
    {"id": "cover", "prompt": "Which cover?", "required": True, "mode": "single", "options": COLOURS, "other": True}]}
MANY = {"version": "v1", "type": "questions", "questions": [
    *ONE["questions"], {"id": "sizes", "prompt": "Which sizes?", "mode": "multi", "options": [{"id": "s", "label": "Small"}, {"id": "l", "label": "Large"}]},
    {"id": "name", "prompt": "Name it", "mode": "text"}]}
CONFIRM = {"version": "v1", "type": "confirm", "reason": "required", "reason_label": "What is missing?", "min": 1, "max": 1,
           "tick": [{"id": "x", "label": "Post"}, {"id": "y", "label": "Shop"}]}
YES_NO = [{"id": "accept", "label": "Print it"}, {"id": "reject", "label": "Not yet"}]
BLUE = {"action": "respond", "answers": [{"question": "cover", "options": ["a"]}]}
RED = {"action": "respond", "answers": [{"question": "cover", "options": ["b"]}]}


class Gateway:
    """What main.FromBoard answers the board."""

    def __init__(self, desk):
        self.desk, self.away, self.lose_reply, self.after = desk, False, False, None

    async def give(self, source, command):
        if self.away:
            raise ConnectionError("the gateway does not answer")
        w = self.desk.w
        try:
            got = {"status": 200, "body": await commands.give(w.repo, source, json.loads(command), w.clock())}
        except Refused as e:
            got = {"status": e.status, "body": e.body}
        if self.after:
            await self.after()
        if self.lose_reply:
            raise TimeoutError
        return json.dumps(got)


class Desk:
    """The page on one side, the made-up connector on the other."""

    def __init__(self, world):
        self.w, self.version = world, 0
        self.gateway = Gateway(self)
        self.app = build_app(db=world.bdb, clock=lambda: world.clock() // 1000, answer_enabled=True, gateway=self.gateway)
        world.bdb._conn.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
        for name, scopes in (("owner", "read,write,human"), ("bot", "read,write")):
            world.bdb._conn.execute("insert into api_tokens(name, token_hash, scopes, created_at) values (?, ?, ?, 1)", (name, hash_token(f"lb_{name}"), scopes))

    async def call(self, method, path, body=None, who="owner"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://t", headers={"Authorization": f"Bearer lb_{who}"}) as c:
            r = await c.request(method, path, json=body)
            return r.status_code, r.json()

    async def ask(self, form=ONE, *, state="todo", rid="Q", about="W", **q):
        """The question's record, as the connector sends it."""
        self.version += 1
        options = YES_NO if form and form["type"] == "confirm" else COLOURS
        more = {"waits_on": "human:owner"} if state == "todo" else {"waits_on": None}
        m = self.w.record(rid, self.version, kind="question", title="Which cover?", state=state, project="DEMO", url="https://desk.example/q", **more,
                          links=[{"type": "about", "to": f"desk:{about}"}],
                          question={"text": "Which cover?", "code": f"K-{rid}", "status": "open", "options": options, "pick": options[0]["id"],
                                    **({"form": form} if form else {}), **q})
        m["record"]["fingerprint"] = f"f{self.version}"
        if state != "todo":
            del m["record"]["waits_on"]
        [r] = await self.w.send(m)
        assert r["status"] == "accepted" and self.w.states()[m["id"]] == "used", self.w.gdb.rows("select reason from messages where state != 'used'")

    async def open(self, form=ONE, **q):
        await self.w.send(self.w.record("W", 1, title="Make the cover", project="DEMO", own_task=True, state="in_progress", addresses=["desk:W"]))
        await self.ask(form, **q)
        return self

    async def view(self, code="K-Q"):
        return (await self.call("GET", f"/api/decisions/{code}"))[1]

    async def press(self, body=BLUE, seq=None, who="owner", code="K-Q"):
        seq = (await self.view(code))["seq"] if seq is None else seq
        return await self.call("POST", f"/api/decisions/{code}/card-answer", {**body, "expected_seq": seq}, who)

    async def needs(self):
        return [r["reply_code"] for r in (await self.call("GET", "/api/needs-you"))[1]]

    async def take(self):
        status, got, _ = await self.w.ask("POST", "/commands/take", {"contract": 1})
        assert status == 200, got
        return got["commands"]

    async def report(self, c, status, hear=True, **more):
        body = {"contract": 1, "status": status, "evidence": more.pop("evidence", "seen"), "lease": c["lease"], **more}
        got = await self.w.ask("POST", f"/commands/{c['id']}/report", body)
        if hear and got[2]:
            await self.hear()
        return got[0]

    async def hear(self):
        try:
            await tell(self.w.repo, self.w.board, "desk")
        except BoardDown:
            pass

    async def history(self, key="DEMO-1"):
        """The task's lines about commands, oldest first."""
        _, t = await self.call("GET", f"/api/tasks/{key}?activity_limit=50")
        return [r["kind"].removeprefix("task.message_") for r in reversed(t["activity"]) if r["type"] == "event" and r["kind"].startswith("task.message_")]

    async def sent(self, key="DEMO-1"):
        return (await self.call("GET", f"/api/tasks/{key}/messages"))[1]["messages"]


@pytest.fixture
def desk(world):
    return Desk(world)


async def test_he_answers_the_connector_collects_it_once_and_he_sees_it_arrive(desk):
    await desk.open()
    v = await desk.view()
    assert v["card_form"]["pick"] == "a" and v["card_form"]["questions"][0]["other"] is True and await desk.needs() == ["K-Q"]
    status, got = await desk.press()
    assert (status, got["status"], got["answer"], got["answered_via"]) == (200, "answered", "Blue", "loopboard") and await desk.needs() == []
    [c] = await desk.take()
    assert (c["kind"], c["record"], c["text"], c["from"]) == ("answer", "Q", "Blue", "human:owner")
    assert c["answer"] == {"form_version": "v1", "action": "respond", "questions": [{"id": "cover", "options": ["a"]}]}, "by id, not by its words"
    assert c["task"] == {"key": "DEMO-1", "summary": "Make the cover"} and await desk.take() == []
    [m] = await desk.sent()
    assert (m["state"], m["text"], m["decision_code"], m["source"]) == ("queued", "Blue", "K-Q", "desk")
    assert await desk.report(c, "delivered", evidence="written on the request", link="https://desk.example/q#a") == 200
    v = await desk.view()
    assert (v["status"], v["answer"], v["outcome_evidence"]) == ("done", "Blue", "Answered in Desk") and v["delivered_at"]
    assert await desk.history() == ["queued", "delivered"] and await desk.needs() == []
    [m] = await desk.sent()
    assert (m["state"], m["link"]) == ("delivered", "https://desk.example/q#a")
    assert [x["command"] for x in await desk.sent("DEMO-2")] == [c["id"]], "the question's own task shows it too"
    # The source says later what came of it, and an agent may reply.
    await desk.report(c, "acted", reply="Printing.", reply_by="Desk bot")
    assert await desk.history() == ["queued", "delivered", "acted"] and (await desk.sent())[0]["reply"] == "Printing."
    await desk.ask(state="done", status="done", answer="Blue", answered_via="board", outcome="Printed 200")
    v = await desk.view()
    assert (v["status"], v["answer"], v["outcome_evidence"]) == ("done", "Blue", "Printed 200")
    assert not [e for e in v["events"] if e["kind"] == "decision.rejected"]


@pytest.mark.parametrize("form, body, want, words", [
    (MANY, {"action": "respond", "answers": [{"question": "cover", "options": [], "text": "Green"}, {"question": "sizes", "options": ["s", "l"]},
                                             {"question": "name", "text": "Dawn"}]},
     {"action": "respond", "questions": [{"id": "cover", "text": "Green"}, {"id": "sizes", "options": ["s", "l"]}, {"id": "name", "text": "Dawn"}]},
     "Green, Small, Large, Dawn"),
    (CONFIRM, {"action": "accept", "options": ["y"]}, {"action": "accept", "ticked": ["y"]}, "Print it: Shop"),
    (CONFIRM, {"action": "reject", "reason": "The spine"}, {"action": "reject", "reason": "The spine"}, "Not yet: The spine")])
async def test_both_kinds_of_form(desk, form, body, want, words):
    await desk.open(form)
    status, got = await desk.press(body)
    assert status == 200 and got["answer"] == words
    [c] = await desk.take()
    assert c["answer"] == {"form_version": "v1", **want} and c["text"] == words


@pytest.mark.parametrize("form, body", [
    (ONE, {"action": "accept"}), (ONE, {"action": "respond", "answers": [{"question": "cover", "options": ["zz"]}]}), (ONE, {"action": "respond", "answers": []}),
    (CONFIRM, {"action": "accept"}), (CONFIRM, {"action": "accept", "options": ["x", "y"]}), (CONFIRM, {"action": "reject"})])
async def test_what_does_not_fit_the_form_never_waits(desk, form, body):
    await desk.open(form)
    assert (await desk.press(body))[0] == 422 and await desk.take() == [] and await desk.needs() == ["K-Q"]


async def test_send_pressed_twice(desk):
    await desk.open()
    seq = (await desk.view())["seq"]
    got = await asyncio.gather(*(desk.press(seq=seq) for _ in range(3)))
    assert {s for s, _ in got} <= {200, 409} and all(b.get("status") == "answered" or b["error"] == "already_answered" for _, b in got)
    assert len(await desk.take()) == 1 and await desk.history() == ["queued"]
    assert (await desk.press(RED, seq=seq))[1]["error"] == "already_answered"


async def test_only_he_answers(desk):
    await desk.open()
    assert (await desk.press(who="bot"))[0] == 403 and await desk.take() == []


async def test_the_gateway_is_away(desk):
    await desk.open()
    desk.gateway.away = True
    assert await desk.press() == (503, {"error": "no_answer"})
    assert await desk.needs() == ["K-Q"] and await desk.history() == []
    desk.gateway.away = False
    assert (await desk.press())[0] == 200 and len(await desk.take()) == 1


async def test_the_reply_of_the_gateway_is_lost(desk):
    """The gateway has the answer and the board does not know. Pressing again is the same answer; with another choice the first
    one stands, and he sees which."""
    await desk.open()
    desk.gateway.lose_reply = True
    assert (await desk.press())[0] == 503
    desk.gateway.lose_reply = False
    status, got = await desk.press(RED)
    assert (status, got["error"], got["decision"]["answer"]) == (409, "already_answered", "Blue")
    [c] = await desk.take()
    assert c["text"] == "Blue" and await desk.take() == []
    await desk.report(c, "delivered")
    assert (await desk.view())["answer"] == "Blue" and await desk.history() == ["queued", "delivered"]


@pytest.mark.parametrize("status, want", [("delivered", "done"), ("unsure", "answered"), ("not_sent", "open")])
async def test_the_board_failed_right_after_giving_it_and_learns_it_from_the_report(desk, status, want):
    await desk.open()
    desk.gateway.lose_reply = True
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, status, **({"reason": "refused"} if status == "not_sent" else {}))
    v = await desk.view()
    assert v["status"] == want and v["answer"] == (None if want == "open" else "Blue")
    assert (await desk.history())[0] == "queued" and len(await desk.history()) == 2
    if want == "open":  # and the next answer is a new one
        desk.gateway.lose_reply = False
        assert (await desk.press(RED))[0] == 200 and [c["text"] for c in await desk.take()] == ["Red"]


async def test_the_connector_is_faster_than_the_board(desk):
    await desk.open()

    async def collected():
        [c] = await desk.take()
        await desk.report(c, "delivered")
    desk.gateway.after = collected
    assert (await desk.press())[0] == 200
    assert (await desk.view())["status"] == "done" and await desk.history() == ["queued", "delivered"]


@pytest.mark.parametrize("reason", ["agent_off", "record_paused", "text_not_allowed", "refused", "unknown_command", "a_word_of_its_own"])
async def test_not_sent_the_question_is_open_again_and_says_why(desk, reason):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, "not_sent", reason=reason, evidence="Desk said no")
    v = await desk.view()
    assert (v["status"], v["answer"], v["answered_via"]) == ("open", None, None) and await desk.needs() == ["K-Q"]
    back = v["card_form"]["not_sent"]
    assert (back["reason"], back["text"], back["evidence"]) == (reason, "Blue", "Desk said no")
    assert await desk.history() == ["queued", "not_sent"]
    # He answers again. Late words about the first answer move nothing.
    assert (await desk.press(RED))[0] == 200
    [second] = await desk.take()
    assert second["id"] != c["id"]
    await desk.report(c, "not_sent", reason=reason)
    assert await desk.needs() == [] and (await desk.view())["answer"] == "Red"
    await desk.report(second, "delivered")
    assert (await desk.view())["answer"] == "Red" and await desk.history() == ["queued", "not_sent", "queued", "delivered"]


async def test_a_question_whose_choices_are_only_in_its_form_opens_again(desk):
    await desk.w.send(desk.w.record("W", 1, title="Make the cover", project="DEMO", own_task=True, state="in_progress", addresses=["desk:W"]))
    m = desk.w.record("Q", 2, kind="question", title="Which cover?", state="todo", project="DEMO", waits_on="human:owner", links=[{"type": "about", "to": "desk:W"}],
                      question={"text": "Cover and sizes?", "code": "K-Q", "status": "open", "form": MANY})
    await desk.w.send(m)
    assert (await desk.press({"action": "respond", "answers": [{"question": "cover", "options": ["b"]}, {"question": "sizes", "options": ["s"]}]}))[1]["answer"] == "Red, Small"
    [c] = await desk.take()
    await desk.report(c, "not_sent", reason="agent_off")
    v = await desk.view()
    assert (v["status"], v["options"], v["card_form"]["not_sent"]["text"]) == ("open", [], "Red, Small") and await desk.needs() == ["K-Q"]


async def test_it_waits_and_says_why(desk):
    await desk.open()
    await desk.press()
    for _ in range(2):  # every run says it again; the history says it once
        [c] = await desk.take()
        await desk.report(c, "waiting", reason="source_down", evidence="no connection")
    [m] = await desk.sent()
    assert (m["state"], m["held_reason"]) == ("queued", "source_down") and await desk.needs() == []
    assert await desk.history() == ["queued", "waits"]
    [c] = await desk.take()
    await desk.report(c, "delivered")
    assert (await desk.sent())[0]["held_reason"] is None and (await desk.view())["status"] == "done"


async def test_unsure_stays_off_needs_you_until_somebody_knows(desk):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, "unsure")
    assert await desk.needs() == [] and (await desk.sent())[0]["held_reason"] == "unsure"
    await desk.w.minute(2 * DAY)
    assert await desk.needs() == [], "it may be there, so it never comes back by its age"
    [again] = await desk.take()
    assert again["unsure"] is True and again["id"] == c["id"]
    await desk.report(again, "delivered")
    assert (await desk.view())["status"] == "done"


async def test_unsure_and_the_source_says_what_stands_there(desk):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, "unsure")
    await desk.ask(state="done", status="answered", answer="Red", answered_by="human:sam", answered_via="source", answered_at=desk.w.iso())
    v = await desk.view()
    assert (v["status"], v["answer"], v["answered_by"], v["answered_via"]) == ("answered", "Red", "human:sam", None)
    await desk.report(c, "delivered")
    assert (await desk.view())["answer"] == "Red"


async def test_a_run_that_died_is_unsure(desk):
    await desk.open()
    await desk.press()
    await desk.take()
    await desk.w.minute(6 * MINUTE)
    assert (await desk.sent())[0]["held_reason"] == "unsure" and await desk.needs() == []


async def test_nobody_collects_it_for_a_day(desk):
    await desk.open()
    await desk.press()
    await desk.w.minute(DAY - 2 * MINUTE)
    assert await desk.needs() == []
    await desk.w.minute(3 * MINUTE)
    assert await desk.needs() == ["K-Q"] and (await desk.view())["card_form"]["not_sent"]["reason"] == "too_old"
    assert await desk.take() == [] and await desk.history() == ["queued", "not_sent"]


async def test_an_answer_thought_lost_arrived_after_all(desk):
    """Marked not sent, then found there: it counts. A newer one nobody holds is taken back, so there is one answer."""
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, "not_sent", reason="refused")
    assert await desk.needs() == ["K-Q"]
    await desk.press(RED)
    await desk.report(c, "delivered")
    assert await desk.take() == [], "Red does not go any more"
    v = await desk.view()
    assert (v["status"], v["answer"]) == ("answered", "Blue") and await desk.needs() == []


async def test_an_answer_thought_lost_arrived_and_he_gave_no_other(desk):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, "not_sent", reason="refused")
    await desk.report(c, "delivered")
    v = await desk.view()
    assert (v["status"], v["answer"]) == ("done", "Blue") and await desk.needs() == [] and await desk.history() == ["queued", "not_sent", "delivered"]


async def test_the_question_changed_before_he_pressed(desk):
    await desk.open()
    seq = (await desk.view())["seq"]
    await desk.ask({**ONE, "version": "v2"})
    status, got = await desk.press(seq=seq)
    assert (status, got["error"]) == (409, "stale_seq") and got["decision"]["card_form"] and await desk.take() == []


@pytest.mark.parametrize("record_first", [True, False])
async def test_the_question_changed_before_his_answer_arrived(desk, record_first):
    await desk.open()
    await desk.press()
    new = {**ONE, "version": "v2", "questions": [{**ONE["questions"][0], "options": [{"id": "g", "label": "Green"}]}]}
    changed = dict(options=[{"id": "g", "label": "Green"}], pick="g", text="Which cover now?")
    [c] = await desk.take()
    if record_first:
        await desk.ask(new, **changed)
        assert (await desk.view())["question"] == "Which cover?" and await desk.needs() == [], "it reads as he answered it, until his answer ends"
    await desk.report(c, "not_sent", reason="question_changed")
    if not record_first:
        v = await desk.view()
        assert "card_form" not in v and v["not_sent"]["reason"] == "question_changed", "no choices for the old question"
        assert (await desk.press(seq=v["seq"]))[1]["error"] == "answer_at_source"
        await desk.ask(new, **changed)
    v = await desk.view()
    assert (v["question"], v["options"], v["pick"]) == ("Which cover now?", ["Green"], "Green") and await desk.needs() == ["K-Q"]
    assert v["card_form"]["questions"][0]["options"][0]["id"] == "g" and v["card_form"]["not_sent"]["text"] == "Blue"
    assert (await desk.press({"action": "respond", "answers": [{"question": "cover", "options": ["g"]}]}))[0] == 200
    assert [c["answer"]["form_version"] for c in await desk.take()] == ["v2"]


@pytest.mark.parametrize("record_first", [True, False])
async def test_the_question_was_answered_there_first(desk, record_first):
    there = dict(state="done", status="answered", answer="Red", answered_by="human:sam", answered_via="source")
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    if record_first:
        await desk.ask(**there)
    await desk.report(c, "not_sent", reason="already_answered")
    assert await desk.needs() == []
    if not record_first:
        assert (await desk.view())["answer"] is None
        await desk.ask(**there)
    v = await desk.view()
    assert (v["status"], v["answer"], v["answered_by"], v["answered_via"]) == ("answered", "Red", "human:sam", None)
    assert await desk.needs() == [] and (await desk.sent())[0]["not_sent_reason"] == "already_answered"


@pytest.mark.parametrize("reason", ["question_gone", "record_done", "record_canceled", "record_not_found"])
async def test_a_question_that_is_over_does_not_come_back(desk, reason):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.report(c, "not_sent", reason=reason)
    assert await desk.needs() == [] and (await desk.view())["status"] == "moot"


async def test_the_question_is_gone_while_his_answer_waits(desk):
    await desk.open()
    await desk.press()
    await desk.w.send(desk.w.gone("Q", 9))
    await desk.w.minute(DAY + MINUTE)
    assert await desk.needs() == [] and (await desk.view())["status"] == "moot"


async def test_the_source_is_switched_off(desk):
    await desk.open()
    desk.w.gdb._conn.execute("update sources set switched_on = 0 where source = 'desk'")
    assert await desk.press() == (409, {"error": "switched_off"})
    assert await desk.needs() == ["K-Q"]
    # Switched off with an answer already waiting: it ends after a day like any other.
    desk.w.gdb._conn.execute("update sources set switched_on = 1")
    await desk.press()
    desk.w.gdb._conn.execute("update sources set switched_on = 0")
    await desk.w.minute(DAY + MINUTE)
    assert await desk.needs() == ["K-Q"]


async def test_the_board_is_away_when_it_is_reported(desk):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    desk.w.board.down = True
    await desk.report(c, "delivered")
    assert (await desk.view())["status"] == "answered"
    desk.w.board.down, desk.w.board.lose_answer = False, True
    await desk.w.minute()
    desk.w.board.lose_answer = False
    await desk.w.minute()
    assert (await desk.view())["status"] == "done" and await desk.history() == ["queued", "delivered"], "told twice, written once"
    assert desk.w.gdb.rows("select 1 from commands where told < rev") == []


async def test_a_listing_that_still_shows_it_open_brings_nothing_back(desk):
    await desk.open()
    await desk.press()
    await desk.ask()
    [c] = await desk.take()
    assert await desk.needs() == []
    await desk.report(c, "delivered")
    await desk.ask(details="Read before the answer was there")
    v = await desk.view()
    assert (v["status"], v["answer"]) == ("done", "Blue") and await desk.needs() == []
    assert not [e for e in v["events"] if e["kind"] in ("decision.rejected", "decision.follow_up")]


@pytest.mark.parametrize("why", ["no form", "not declared"])
async def test_a_question_that_must_be_answered_at_its_source(desk, why):
    if why == "not declared":
        desk.w.gdb._conn.execute("update sources set commands = '[\"note\"]'")
    await desk.open(None if why == "no form" else ONE)
    v = await desk.view()
    assert "card_form" not in v and v["answer_at"] == {"source": "desk", "ref": "W", "url": "https://desk.example/q", "page": True, "gateway": True}
    assert (await desk.press())[1]["error"] == "answer_at_source" and await desk.take() == []


async def test_any_other_command_gets_its_history_the_same_way(desk):
    """Slice 6: a note needs nothing more of this part."""
    await desk.open()
    note = {"id": "n1", "kind": "note", "from": "human:owner", "record": "W", "text": "Hurry", "task": {"key": "DEMO-1", "summary": "Make the cover"}}
    await commands.give(desk.w.repo, "desk", note, desk.w.clock())
    [c] = await desk.take()
    await desk.report(c, "acted", reply="On it", reply_by="Desk bot")
    [m] = await desk.sent()
    assert (m["kind"], m["state"], m["reply"]) == ("comment", "acted", "On it") and await desk.history() == ["queued", "delivered", "acted"]


async def test_switched_off_on_the_board(desk):
    await desk.open()
    desk.app.state.answer_enabled = False
    assert "card_form" not in await desk.view() and (await desk.press())[0] == 404


async def test_the_question_is_gone_but_his_answer_had_arrived(desk):
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    await desk.w.send(desk.w.gone("Q", 9))
    v = await desk.view()
    assert (v["status"], v["answer"]) == ("answered", "Blue") and await desk.needs() == []
    await desk.report(c, "delivered")
    assert (await desk.view())["status"] == "done"


async def test_its_task_is_closed_by_hand_meanwhile(desk):
    """The question's task and the work's, both: an answer that did not go still comes back to him."""
    await desk.open()
    await desk.press()
    [c] = await desk.take()
    for key in ("DEMO-1", "DEMO-2"):
        await desk.call("POST", f"/api/tasks/{key}/confirm-done")
    await desk.report(c, "not_sent", reason="agent_off")
    assert (await desk.view())["status"] == "open" and await desk.needs() == ["K-Q"]
    assert (await desk.press(RED))[0] == 200 and [c["text"] for c in await desk.take()] == ["Red"]


async def test_the_question_moves_to_other_work_while_his_answer_is_on_its_way(desk):
    await desk.open()
    await desk.w.send(desk.w.record("W2", 1, title="Another cover", project="DEMO", own_task=True, state="in_progress", addresses=["desk:W2"]))
    await desk.press()
    [c] = await desk.take()
    await desk.ask(about="W2")
    await desk.report(c, "delivered")
    v = await desk.view()
    assert (v["status"], v["answer"]) == ("done", "Blue") and len(await desk.sent(v["task_key"])) == 1


async def test_the_source_stops_taking_answers_with_one_waiting(desk):
    await desk.open()
    await desk.press()
    desk.w.gdb._conn.execute("update sources set commands = '[]'")
    await desk.ask(details="more")
    await desk.w.minute(DAY + MINUTE)
    v = await desk.view()
    assert (v["status"], v["not_sent"]["reason"]) == ("open", "too_old") and "card_form" not in v and await desk.needs() == ["K-Q"]


async def test_the_board_cannot_write_after_the_gateway_took_it(desk, monkeypatch):
    await desk.open()

    async def fails(*a, **k):
        raise RuntimeError("the database is busy")
    with monkeypatch.context() as m:
        m.setattr(source_answers, "handed_over", fails)
        with pytest.raises(RuntimeError):
            await desk.press()
    assert await desk.needs() == ["K-Q"]
    status, got = await desk.press()
    assert (status, got["answer"]) == (200, "Blue") and len(await desk.take()) == 1 and await desk.history() == ["queued"]


async def test_two_tabs_with_two_answers(desk):
    await desk.open()
    seq = (await desk.view())["seq"]
    got = await asyncio.gather(desk.press(BLUE, seq=seq), desk.press(RED, seq=seq))
    [c] = await desk.take()
    assert sorted(s for s, _ in got) == [200, 409] and (await desk.view())["answer"] == c["text"]
    assert next(b for s, b in got if s == 409)["decision"]["answer"] == c["text"], "the other tab sees which one stands"


async def test_acted_at_once(desk):
    await desk.open(CONFIRM)
    await desk.press({"action": "reject", "reason": "The spine"})
    [c] = await desk.take()
    await desk.report(c, "acted", reply="Fixing it", reply_by="Desk bot")
    v = await desk.view()
    assert (v["status"], v["answer"]) == ("done", "Not yet: The spine") and await desk.history() == ["queued", "delivered", "acted"]


async def test_the_day_ends_while_a_run_holds_it(desk):
    """Too old while held: what the run reports still counts."""
    await desk.open()
    await desk.press()
    await desk.w.minute(DAY - MINUTE)
    [c] = await desk.take()
    await desk.w.minute(2 * MINUTE)
    assert await desk.needs() == []
    await desk.report(c, "delivered")
    assert (await desk.view())["status"] == "done" and await desk.needs() == []


async def test_long_words(desk):
    form = {"version": "v1", "type": "questions", "questions": [{"id": f"q{n}", "prompt": "P" * 900, "mode": "text"} for n in range(8)]}
    await desk.open(form)
    status, got = await desk.press({"action": "respond", "answers": [{"question": f"q{n}", "text": "t" * 1000} for n in range(8)]})
    assert status == 200 and len(got["answer"]) <= 300
    [c] = await desk.take()
    assert [len(q["text"]) for q in c["answer"]["questions"]] == [1000] * 8 and len(c["text"]) <= 2000


def test_the_page_has_words_for_every_reason_of_the_contract():
    root = Path(__file__).resolve().parents[2]
    contract, page = (root / "docs" / "contract.md").read_text(), (root / "web" / "src" / "cardAnswer.ts").read_text()
    for name, status, more in (("HELD_AT", "waiting", {"unsure"}), ("NOT_SENT_AT", "not_sent", set())):
        said = set(re.findall(r"`(\w+)`", re.search(rf"\*\*Reasons for `{status}`:\*\*(.*?)\n\n", contract, re.S).group(1)))
        words = re.search(rf"const {name}: .*? = \{{\n(.*?)\n\}}", page, re.S).group(1)
        assert set(re.findall(r"^  (\w+):", words, re.M)) == said | more
    assert set(source_answers.OVER) < said
