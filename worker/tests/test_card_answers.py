"""His answer to a question card, given on the board (loopboard#73): queued once, and the question follows what became of it."""
import json
import re
from pathlib import Path

import pytest

from loopboard import card_answers, reads
from loopboard import runner_queue as rq
from tests.test_auth import NOW, access_app, add_token, bearer
from tests.test_ingest import post
from tests.test_ingest_decisions import decision
from tests.test_question_cards import CARD, CARD2, URL, card, issue
from tests.test_reads_decisions import mk_decision
from tests.test_runner_queue import owner

ROOT = Path(__file__).resolve().parents[2]
CODE, CODE2 = "pc:0a1b2c3d", "pc:9f8e7d6c"
V = "0123456789abcdef"
FORM = {"version": V, "type": "confirm", "reason": "optional"}
QUESTIONS = {"version": V, "type": "questions", "questions": [
    {"id": "q1", "prompt": "How long?", "required": True, "mode": "single", "options": [{"id": "a", "label": "A week"}, {"id": "b", "label": "A month"}]},
    {"id": "q2", "prompt": "Which?", "mode": "multi", "other": True, "options": [{"id": "x", "label": "Red"}, {"id": "y", "label": "Blue"}]}]}
FOUND = {"answer": "Not yet: QA", "answered_by": "human:owner", "answered_at": NOW - 5}
LATER = "2026-11-12T11:00:00+07:00"


class Board:
    def __init__(self, make_app, client_for, answers="DEMO", **kw):
        self.now = [NOW]
        self.app, self.repo = access_app(lambda **k: make_app(answer_enabled=True, nudge_enabled=True, paperclip_notes="DEMO",
                                                              paperclip_answers=answers, **{**k, "clock": lambda: self.now[0], **kw}))
        self.client_for = client_for

    async def start(self, *cards, **over):
        await self.repo.execute("insert into projects(key,name,created_at) values ('DEMO','DEMO',1)")
        self.pc = await add_token(self.repo, name="pc", scopes="ingest", source="paperclip")
        self.tok = await add_token(self.repo, name="notes", scopes="runner:paperclip")
        await self.sync(cards=list(cards) or [card(form=FORM)], **over)
        return self

    async def sync(self, **over):
        r = await post(self.client_for, self.app, self.pc, [issue(**over)], source="paperclip")
        assert r.status_code == 200, r.text

    async def call(self, method, path, body=None, headers=None):
        async with self.client_for(self.app) as c:
            return await c.request(method, path, json=body, headers=headers or owner())

    async def answer(self, code=CODE, headers=None, seq=None, **body):
        seq = (await decision(self.repo, code))["seq"] if seq is None else seq
        return await self.call("POST", f"/api/decisions/{code}/card-answer", {"expected_seq": seq, **({"action": "accept"} | body)}, headers)

    async def needs(self):
        return [r["reply_code"] for r in (await self.call("GET", "/api/needs-you")).json()]

    async def pull(self, query="?kind=answer"):
        return (await self.call("GET", f"/api/runners/paperclip/messages{query}", headers=bearer(self.tok))).json()["messages"]

    async def ack(self, mid, state, **body):
        return await self.call("POST", f"/api/runners/paperclip/messages/{mid}/ack", {"state": state, "evidence": "x", **body}, bearer(self.tok))

    async def messages(self):
        return (await self.call("GET", "/api/tasks/DEMO-1/messages")).json()["messages"]

    async def status(self, code=CODE):
        return (await decision(self.repo, code))["status"]


@pytest.fixture
def board(make_app, client_for):
    return lambda **kw: Board(make_app, client_for, **kw)


# --- the switch ---------------------------------------------------------------------------------------------------

def test_the_switch_ships_off():
    assert '"PAPERCLIP_ANSWERS": ""' in (ROOT / "worker" / "wrangler.jsonc").read_text()


@pytest.mark.parametrize("kw, code", [({"answers": None}, 404), ({"answers": ""}, 404), ({"answers": "SHOP"}, 409)])
async def test_switched_off_a_card_is_answered_in_paperclip_as_before(board, kw, code):
    b = await board(**kw).start()
    assert (await b.answer()).status_code == code
    (row,) = (await b.call("GET", "/api/needs-you")).json()
    page = (await b.call("GET", "/api/tasks/DEMO-1")).json()
    assert "card_form" not in json.dumps([row, page]) and row["decision"]["answer_at"]["ref"] == "OPS-1"
    assert await b.status() == "open" and await b.messages() == []


async def test_a_card_without_a_form_stays_in_paperclip(board):
    b = await board().start(card(), card(CARD2, link_only=True, form=FORM))
    assert "card_form" not in json.dumps((await b.call("GET", "/api/tasks/DEMO-1")).json())
    for code in (CODE, CODE2):
        r = await b.answer(code)
        assert (r.status_code, r.json()["error"]) == (409, "answer_at_source")


async def test_switched_off_again_the_queue_hands_out_no_answer(board):
    b = await board().start()
    await b.answer()
    assert len(await b.pull()) == 1
    b.app.state.paperclip_answers = ""
    assert await b.pull() == []


# --- answering ----------------------------------------------------------------------------------------------------

async def test_the_reads_say_how_it_may_be_answered(board):
    b = await board().start()
    want = {"type": "confirm", "reason": "optional", "accept": "Merge it", "reject": "Not yet"}
    (row,) = (await b.call("GET", "/api/needs-you?limit=5")).json()["rows"]
    page = (await b.call("GET", "/api/tasks/DEMO-1")).json()
    one = (await b.call("GET", f"/api/decisions/{CODE}")).json()
    assert row["decision"]["card_form"] == page["ask"]["decision"]["card_form"] == page["open_asks"][0]["decision"]["card_form"] \
        == one["card_form"] == want
    assert row["decision"]["seq"] == one["seq"]


async def test_an_answer_leaves_needs_you_and_waits_for_the_script(board):
    b = await board().start(waiting_on="human:owner")
    r = await b.answer(action="reject", reason="Wait for QA")
    assert r.status_code == 200 and (r.json()["status"], r.json()["answer"], r.json()["answered_via"]) == ("answered", "Not yet: Wait for QA", "loopboard")
    assert await b.needs() == []  # nor does the issue, still stored as his, take its place
    (m,) = await b.pull()
    assert (m["kind"], m["target"], m["text"], m["on_board"], m["state"], m["decision_code"]) == (
        "answer", "paperclip:OPS-1", "Not yet: Wait for QA", True, "queued", CODE)
    assert m["card_answer"] == {"id": CARD, "version": V, "kind": "request_confirmation", "url": f"{URL}#interaction-{CARD}",
                                "action": "reject", "options": [], "reason": "Wait for QA", "answers": []}
    assert await b.pull("") == [] and await b.pull("?state=delivered") == []  # a script that knows only notes never sees it
    assert not any(r.get("no_question") for r in await reads.stalled(b.repo, now=NOW))
    page = (await b.call("GET", "/api/tasks/DEMO-1")).json()
    assert "open_asks" not in page and not page["waits_on_you"]
    assert page["last"]["message"] == {"kind": "answer", "text": "Not yet: Wait for QA", "runner": "paperclip", "delivered_at": None,
                                       "acted_at": None, "reply": None, "link": None, "not_sent_reason": None}


async def test_a_question_card_takes_an_answer_to_each(board):
    b = await board().start(card(kind="ask_user_questions", buttons=[], form=QUESTIONS))
    given = [{"question": "q2", "options": ["x"], "text": " Green "}, {"question": "q1", "options": ["b"]}]
    r = await b.answer(action="respond", answers=given)
    assert r.json()["answer"] == "A month, Red, Green"
    (m,) = await b.pull()
    assert m["card_answer"]["answers"] == [{"question": "q2", "options": ["x"], "text": "Green"}, {"question": "q1", "options": ["b"], "text": None}]


BOXES = {**FORM, "reason": "required", "options": [{"id": "a", "label": "Red"}, {"id": "b", "label": "Blue"}], "min": 1, "max": 1}


@pytest.mark.parametrize("form, body", [
    (FORM, {"action": "respond", "answers": [{"question": "q1", "options": ["a"]}]}), (FORM, {"options": ["a"]}), (FORM, {"reason": "x"}),
    ({**FORM, "reason": "no"}, {"action": "reject", "reason": "x"}), (BOXES, {"action": "reject"}), (BOXES, {"action": "reject", "reason": "  "}),
    (BOXES, {}), (BOXES, {"options": ["a", "b"]}), (BOXES, {"options": ["z"]}), (BOXES, {"options": ["a", "a"]}),
    (QUESTIONS, {"action": "accept"}), (QUESTIONS, {"action": "respond"}),
    *((QUESTIONS, {"action": "respond", "answers": a}) for a in (
        [{"question": "q2", "options": ["x"]}], [{"question": "q1", "options": ["a", "b"]}], [{"question": "q1", "options": ["a"], "text": "x"}],
        [{"question": "q1", "options": ["z"]}], [{"question": "q9", "options": ["a"]}], [{"question": "q1", "options": []}],
        [{"question": "q1", "options": ["a"]}, {"question": "q1", "options": ["b"]}])),
    (FORM, {"action": "cancel"}), (FORM, {"action": "reject", "reason": "x" * 1001}), (FORM, {"rememberAction": True})])
async def test_an_answer_the_card_does_not_take_is_refused(board, form, body):
    b = await board().start(card(form=form))
    assert (await b.answer(**body)).status_code == 422
    assert await b.status() == "open" and await b.pull() == []


async def test_only_the_owner_answers_and_only_what_he_saw(board):
    b = await board().start()
    agent = await add_token(b.repo, name="agent", scopes="read,write,answer:relay,runner:paperclip")
    assert (await b.answer(headers=bearer(agent))).status_code == 403
    seq = (await decision(b.repo, CODE))["seq"]
    await b.sync(cards=[card(form={**FORM, "version": "f" * 16}, question="Merge both?")], last_activity_at=LATER)
    r = await b.answer(seq=seq)
    assert (r.status_code, r.json()["error"], r.json()["decision"]["question"]) == (409, "stale_seq", "Merge both?")
    assert r.json()["decision"]["card_form"]["accept"] == "Merge it"  # the form goes on with the new question
    assert (await b.answer()).status_code == 200
    r = await b.answer()  # a second click
    assert (r.status_code, r.json()["error"]) == (409, "already_answered") and len(await b.pull()) == 1
    assert (await b.answer("pc:nothere", seq=1)).status_code == 404


async def test_a_d_code_and_a_card_on_one_task_stay_apart(board):
    b = await board().start()
    tid = (await b.repo.first("select id from tasks"))["id"]
    await mk_decision(b.repo, "D-5", task_id=tid, source="hermes-asks", question="Merge it?", options=json.dumps(["Yes", "No"]))
    seq = (await decision(b.repo, "D-5"))["seq"]
    # neither route takes the other's question
    assert (await b.answer("D-5")).json()["error"] == "answer_at_source"
    assert (await b.call("POST", f"/api/decisions/{CODE}/answer", {"option": "a", "expected_seq": 0})).json()["error"] == "answer_at_source"
    assert (await b.answer()).status_code == 200
    assert (await b.call("POST", "/api/decisions/D-5/answer", {"option": "b", "expected_seq": seq})).status_code == 200
    rows = await b.repo.query("select runner, target, text, card_answer from runner_messages order by id")
    assert [(r["runner"], r["target"], r["text"], r["card_answer"] is None) for r in rows] == [
        ("paperclip", "paperclip:OPS-1", "Merge it", False), ("hermes", "hermes-ask:D-5", "No", True)]
    hermes = await add_token(b.repo, name="h", scopes="runner:hermes")
    got = (await b.call("GET", "/api/runners/hermes/messages", headers=bearer(hermes))).json()["messages"]
    assert [m["decision_code"] for m in got] == ["D-5"] and "card_answer" not in got[0]
    assert [m["decision_code"] for m in await b.pull()] == [CODE]
    assert (await b.call("GET", "/api/runners/hermes/messages?kind=answer", headers=bearer(hermes))).status_code == 422


# --- what became of it --------------------------------------------------------------------------------------------

async def test_sent_then_the_reply(board):
    b = await board().start(waiting_on="human:owner")
    await b.answer()
    (m,) = await b.pull()
    assert (await b.ack(m["id"], "held", reason="unsure")).json()["state"] == "queued" and await b.needs() == []
    r = (await b.ack(m["id"], "delivered", link=f"{URL}#interaction-{CARD}", source_ref="i@t")).json()
    assert r["state"] == "delivered" and await b.status() == "done"
    d = await decision(b.repo, CODE)
    assert (d["answer"], d["answered_by"], d["outcome_evidence"]) == ("Merge it", m["created_by"], "Answered on its card in Paperclip")
    assert await b.pull() == [] and [x["id"] for x in await b.pull("?state=delivered&kind=answer")] == [m["id"]]
    assert await b.needs() == []
    assert (await b.call("GET", "/api/tasks/DEMO-1")).json()["last"]["kind"] == "task.message_delivered"
    assert (await b.ack(m["id"], "not_sent", reason="agent_paused")).json()["state"] == "delivered" and await b.status() == "done"
    assert (await b.ack(m["id"], "acted", reply="Going on.", reply_by="Builder")).json()["state"] == "acted"
    # the sync read the card before the answer reached it: nothing comes back
    b.now[0] += 60
    await b.sync(cards=[card(form=FORM)], waiting_on="human:owner")
    assert await b.needs() == []
    # the issue moved since, and is his again: that is a new wait
    await b.sync(cards=[], waiting_on="human:owner", last_activity_at=LATER)
    assert await b.needs() == [None]


@pytest.mark.parametrize("reason", ["agent_paused", "agent_off", "too_old", "refused", "card_changed", "not_on_board"])
async def test_not_sent_the_question_is_back_and_says_why(board, reason):
    b = await board().start()
    await b.answer()
    (m,) = await b.pull()
    b.now[0] += 60
    for _ in range(2):
        await b.ack(m["id"], "not_sent", reason=reason)
    assert await b.needs() == [CODE] and await b.pull() == []
    d = await decision(b.repo, CODE)
    assert (d["status"], d["answer"], d["answered_via"], d["answered_at"]) == ("open", None, None, None)
    assert [(x["state"], x["not_sent_reason"], x["text"]) for x in await b.messages()] == [("not_sent", reason, "Merge it")]
    one = (await b.call("GET", f"/api/decisions/{CODE}")).json()
    if reason == "card_changed":  # no buttons for the old text; the next sync brings the new one
        assert "card_form" not in one
        await b.sync(cards=[card(form={**FORM, "version": "f" * 16}, question="Merge both?")])
        one = (await b.call("GET", f"/api/decisions/{CODE}")).json()
        assert one["question"] == "Merge both?"
    assert one["card_form"]["not_sent"] == {"reason": reason, "at": NOW + 60, "text": "Merge it"}
    # answered again: a late word about the first answer changes nothing
    assert (await b.answer(action="reject")).status_code == 200
    await b.ack(m["id"], "not_sent", reason=reason)
    assert await b.status() == "answered" and len(await b.pull()) == 1


async def test_answered_there_first_it_takes_that_answer(board):
    b = await board().start()
    await b.answer()
    (m,) = await b.pull()
    r = (await b.ack(m["id"], "not_sent", reason="card_answered", found=FOUND)).json()
    assert (r["state"], r["not_sent_reason"]) == ("not_sent", "card_answered") and await b.needs() == []
    d = await decision(b.repo, CODE)
    assert (d["status"], d["answer"], d["answered_by"], d["answered_via"], d["outcome_evidence"]) == (
        "done", "Not yet: QA", "human:owner", None, "Answered in Paperclip first")


@pytest.mark.parametrize("reason", ["card_gone", "issue_done", "issue_canceled"])
async def test_a_question_that_is_over_does_not_come_back(board, reason):
    b = await board().start()
    await b.answer()
    (m,) = await b.pull()
    await b.ack(m["id"], "not_sent", reason=reason)
    assert await b.needs() == [] and await b.status() == "moot"


@pytest.mark.parametrize("over, status, answer", [
    ({"settled_cards": [{"id": CARD, "answer": "Not yet", "answered_by": "human:owner", "answered_at": NOW}]}, "done", "Not yet"),
    ({}, "moot", None), ({"status_category": "done", "raw_status": "done", "waiting_on": None}, "moot", None)])
async def test_the_sync_may_hear_first_that_the_card_was_settled(board, over, status, answer):
    b = await board().start()
    await b.answer()
    (m,) = await b.pull()
    await b.sync(cards=[], last_activity_at=LATER, **over)
    d = await decision(b.repo, CODE)
    assert (d["status"], d["answer"]) == (status, answer) and await b.needs() == []
    await b.ack(m["id"], "not_sent", reason="card_answered", found=FOUND)  # the script's word comes after: nothing moves
    assert (await decision(b.repo, CODE))["answer"] == answer and await b.needs() == []


async def test_a_day_without_a_word_the_cron_brings_the_question_back(board):
    b = await board().start(card(form=FORM), card(CARD2, form=FORM))
    await b.answer()
    await b.answer(CODE2)
    first, second = await b.pull()
    await b.ack(second["id"], "held", reason="unsure")  # it may have been pressed
    assert await card_answers.expire(b.repo, now=NOW + rq.NOTE_MAX_AGE) == 0
    assert await card_answers.expire(b.repo, now=NOW + rq.NOTE_MAX_AGE + 1) == 1
    assert (await b.status(), await b.status(CODE2)) == ("open", "answered") and await b.needs() == [CODE]
    assert [m["id"] for m in await b.pull()] == [second["id"]]
    assert await card_answers.expire(b.repo, now=NOW + rq.NOTE_MAX_AGE + 1) == 0


async def test_a_note_takes_none_of_the_answers_words(board):
    b = await board().start()
    n = (await b.call("POST", "/api/tasks/DEMO-1/messages", {"kind": "comment", "text": "Hi"})).json()
    await b.answer()
    (m,) = await b.pull()
    assert [x["id"] for x in await b.pull("")] == [n["id"]] and "card_answer" not in n
    for body in ({"state": "held", "reason": "agent_busy"}, {"state": "not_sent", "reason": "card_gone"},
                 {"state": "not_sent", "reason": "card_answered", "found": FOUND}):
        assert (await b.ack(n["id"], **body)).status_code == 422
    for body in ({"state": "not_sent", "reason": "card_answered"}, {"state": "not_sent", "reason": "too_old", "found": FOUND}):
        assert (await b.ack(m["id"], **body)).status_code == 422
    assert await b.status() == "answered"


def test_the_web_words_every_reason():
    ts = (ROOT / "web" / "src" / "cardAnswer.ts").read_text()
    for name, want in (("ANSWER_HELD", rq.HELD[:3] + rq.HELD_ANSWER), ("ANSWER_NOT_SENT", rq.NOT_SENT + rq.NOT_SENT_ANSWER)):
        block = re.search(rf"export const {name}: .*?= \{{\n(.*?)\n\}}", ts, re.S).group(1)
        assert set(re.findall(r"^  (\w+):", block, re.M)) == set(want) - {"review_format", "card_waits", "no_agent"}  # of a comment only
