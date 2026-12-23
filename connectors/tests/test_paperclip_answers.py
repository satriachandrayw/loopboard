"""His answer pressed on the agent's card (loopboard#73): once, only on the card he saw, and what became of it is said."""
import json
import re

import pytest

from fake_paperclip import POST, READ, iid
from loopboard_connectors import paperclip_answers as pa
from loopboard_connectors import paperclip_cards as cards
from loopboard_connectors import paperclip_notes as pn
from test_paperclip_cards import Q, confirm, one
from test_paperclip_notes import NOW, Queue, World

CHECKBOX = {"version": 1, "prompt": "Which ones go?", "options": [{"id": "a", "label": "Red"}, {"id": "b", "label": "Blue"}], "minSelected": 1}
TWO = {"version": 1, "questions": [{"id": "q1", "prompt": "How long?", "selectionMode": "single", "required": True, "allowOther": False,
                                    "options": [{"id": "a", "label": "A week"}, {"id": "b", "label": "A month"}]},
                                   {"id": "q2", "prompt": "Anything else?", "selectionMode": "single", "options": [{"id": "n", "label": "No"}]}]}


class Both(Queue):
    """The queue with answers in it: they are listed only when asked for."""

    def __call__(self, method, url, headers, body):
        if method == "GET" and not self.down:
            state, _, kind = url.rpartition("?state=")[2].partition("&kind=")
            return 200, {"messages": [dict(n) for n in self.notes if n["state"] == state and n["kind"] == (kind or "comment")]}
        got = super().__call__(method, url, headers, body)
        if method == "POST" and got[0] == 200 and body["state"] == "held":
            self.notes[got[1]["id"] - 1]["held_reason"] = body["reason"]
        return got

    def answer(self, x, action="accept", ref="OPS-1", options=(), reason=None, answers=(), **more):
        return self.add(ref, "words", kind="answer", held_reason=None, card_answer={
            "id": x["id"], "version": cards.version(x), "kind": x["kind"], "url": f"https://p.example.test/issues/{ref}#interaction-{x['id']}",
            "action": action, "options": list(options), "reason": reason, "answers": list(answers)}, **more)


@pytest.fixture
def w(tmp_path, capsys):
    world = World(tmp_path, capsys)
    world.queue = Both()
    world.on = lambda text="answers = true\n": world.config.write_text(world.config.read_text() + text)
    world.on()
    world.fake.add(1)
    yield world
    world.server.shutdown()
    world.server.server_close()


def state(w, k=0):
    n = w.queue.notes[k]
    return n["state"], n.get("reason") if n["state"] != "delivered" else None


# --- what goes to the board ---------------------------------------------------------------------------------------

def form(x):
    return one(x, answers=True).get("form")


def mine(**over):
    return confirm(createdByAgentId="a1", **over)


def test_switched_off_a_card_goes_as_before():
    x = mine()
    assert "form" not in one(x) and {k: v for k, v in one(x, answers=True).items() if k != "form"} == one(x)


def test_a_yes_no_card_has_a_form():
    assert form(mine()) == {"version": cards.version(mine()), "type": "confirm", "reason": "optional"}
    f = form(mine(payload={"rejectRequiresReason": True, "rejectReasonLabel": "What is missing?"}))
    assert (f["reason"], f["reason_label"]) == ("required", "What is missing?")
    assert form(mine(payload={"allowDeclineReason": False}))["reason"] == "no"
    assert form(mine(payload={"target": {"type": "issue_document", "key": "report", "revisionId": iid(1)}}))["type"] == "confirm"


ACCESS = ("toolAction", "secretProposal", "projectGitAuthorization", "connectionAuthorization")


@pytest.mark.parametrize("over", [
    *({"payload": {k: {"version": 1}}} for k in (*ACCESS, "qualityReview", "somethingNew")),
    {"payload": {"target": {"type": "issue_document", "key": "plan", "revisionId": iid(1)}}},
    {"payload": {"target": {"type": "custom", "key": "native_completion_review", "revisionId": "r"}}},
    {"payload": {"target": {"type": "custom", "key": "agent:a2"}}},
    {"payload": {"target": {"type": "issue_attachment", "attachmentId": iid(1)}}},
    *({"kind": k} for k in ("suggest_tasks", "request_item_verdicts", "connection_intent", "suggest_routine", "propose_dashboard_changes", "new_kind")),
    {"createdByAgentId": None}])
def test_a_card_that_does_more_than_record_an_answer_has_none(over):
    assert form({**mine(), **over, "payload": {**mine()["payload"], **over.get("payload", {})}}) is None


def test_a_checkbox_card_lists_its_options_once():
    c = one(mine(kind="request_checkbox_confirmation", payload={**CHECKBOX, "defaultSelectedOptionIds": ["b"]}), answers=True)
    assert c["form"]["options"] == CHECKBOX["options"] and (c["form"]["min"], c["form"]["max"], c["form"]["selected"]) == (1, 2, ["b"])
    assert "Red" not in c.get("context", "")


def questions(*qs):
    return {**mine(kind="ask_user_questions", title=None, summary=None), "payload": {"version": 1, "questions": list(qs)}}


def test_a_question_card_has_each_question():
    x = questions({**Q, "selectionMode": "single", "required": True})
    c = one(x, answers=True)
    assert "context" not in c and c["form"]["questions"] == [
        {"id": "q1", "prompt": "How long must the test run?", "required": True, "mode": "single", "other": True,
         "options": [{"id": "a", "label": "Until 20 Jan", "note": "Six weeks."}, {"id": "b", "label": "Stop now"}]}]
    x["payload"]["questionSet"] = {"questions": [{"id": "q1", "answerMode": "text", "required": False}]}
    assert form(x)["questions"][0]["mode"] == "text" and form(x)["questions"][0]["options"] == []


@pytest.mark.parametrize("change", [
    lambda x: x["payload"].update(runtimeRequestId="r1"), lambda x: x.update(idempotencyKey="mcp-elicit:1"),
    lambda x: x.update(idempotencyKey="onboarding-welcome-choice:1"), lambda x: x["payload"].update(new=1),
    lambda x: x.update(idempotencyKey="paperclip-runner-question:r:1"),
    lambda x: x["payload"].update(questionSet={"questions": [{"id": "q1", "answerMode": "text", "textValidation": {"pattern": "x"}}]}),
    lambda x: x["payload"]["questions"][0].update(prompt="long " * 300),
    lambda x: x["payload"].update(questions=[{**Q, "id": f"q{n}"} for n in range(9)])])
def test_a_question_the_board_cannot_ask_whole_has_no_form(change):
    x = json.loads(json.dumps(questions(Q)))
    assert form(x) is not None
    change(x)
    assert form(x) is None


def test_a_cut_text_says_so_and_the_version_follows_every_word():
    x = mine(payload={"detailsMarkdown": "word " * 400})
    assert form(x)["cut"] is True
    for change in ({"title": "Other"}, {"summary": "Other"}, {"payload": {**x["payload"], "acceptLabel": "Yes"}}, {"addresseeUserId": "u9"}):
        assert cards.version({**x, **change}) != cards.version(x)
    assert cards.version({**x, "updatedAt": "later", "acceptanceBlocker": "x"}) == cards.version(x)


# --- the switch and the limit -------------------------------------------------------------------------------------

def test_answers_are_off_by_default(w):
    w.write()
    w.queue.answer(w.fake.ask(1))
    w.queue.add()
    code, out = w.run()
    assert code == 0 and "answers" not in out and out["sent"] == 1
    assert w.fake.presses == [] and state(w) == ("queued", None)


GOOD = [("accept", {}), ("accept", {"selectedOptionIds": ["a"]}), ("reject", {}), ("reject", {"reason": "Not yet"}),
        ("respond", {"answers": [{"questionId": "q", "optionIds": ["a"], "otherText": "x"}]})]
CARD = f"/api/issues/{iid(1)}/interactions/{iid(2)}"


def test_the_only_new_call_is_one_answer_to_one_card():
    for action, body in GOOD:
        pn.check_call("POST", f"{CARD}/{action}", {}, body, answers=True)
        with pytest.raises(pn.Refused):  # switched off
            pn.check_call("POST", f"{CARD}/{action}", {}, body)
    for path, query, body in [
            (f"{CARD}/accept", {}, {"rememberAction": True}), (f"{CARD}/accept", {}, {"selectedClientKeys": ["a"]}), (f"{CARD}/accept", {"a": "b"}, {}),
            (f"{CARD}/accept", {}, None), (f"{CARD}/reject", {}, {"x": 1}), (f"{CARD}/respond", {}, {"answers": []}),
            (f"{CARD}/respond", {}, {"answers": [{"questionId": "q", "optionIds": [], "x": 1}]}), (f"{CARD}/cancel", {}, {}),
            (f"{CARD}/skip", {}, {}), (f"{CARD}/verdicts", {}, {}), (CARD, {}, {}), (f"{CARD}/accept/x", {}, {}), (f"/api/issues/{iid(1)}", {}, {})]:
        with pytest.raises(pn.Refused):
            pn.check_call("POST", path, query, body, answers=True)


def test_a_bad_switch_stops_before_any_call(w):
    w.write()
    w.on('answers = "yes"\n')
    assert w.run()[0] == 2 and w.fake.calls == []


# --- once ---------------------------------------------------------------------------------------------------------

def test_an_answer_presses_the_card_and_the_reply_comes_back(w):
    x = w.fake.ask(1)
    w.fake.say(1, "I said this before.")
    w.now += 5
    w.queue.answer(x)
    code, out = w.run()
    assert code == 0 and (out["answers"], out["sent"]) == (1, 1)
    assert w.fake.presses == [(x["id"], "accept", {})] and x["status"] == "accepted"
    n = w.queue.notes[0]
    assert n["link"].endswith(x["id"]) and pa.SOURCE_REF.fullmatch(n["source_ref"]).group(1) == iid(1)
    assert w.run()[1]["replies"] == 0
    w.now += 60
    w.fake.say(1, "A person", by="user")
    w.fake.say(1, "Thanks, going on.")
    w.fake.say(1, "And done.")
    w.run()
    assert (n["state"], n["reply"], n["reply_by"]) == ("acted", "Thanks, going on.", "Builder")
    assert {(k, m) for k, m, p in w.fake.calls if "interactions" in p} == {(POST, "POST")}
    assert all(k == READ for k, m, _ in w.fake.calls if m == "GET")


@pytest.mark.parametrize("payload, kind, given, body", [
    (None, "request_confirmation", {"action": "reject", "reason": "Not\\nyet"}, {"reason": "Not\\nyet"}),
    (CHECKBOX, "request_checkbox_confirmation", {"options": ["b"]}, {"selectedOptionIds": ["b"]}),
    (TWO, "ask_user_questions", {"action": "respond", "answers": [{"question": "q1", "options": ["b"], "text": None},
                                                                  {"question": "q2", "options": [], "text": "Call me"}]},
     {"answers": [{"questionId": "q1", "optionIds": ["b"]}, {"questionId": "q2", "optionIds": [], "otherText": "Call me"}]})])
def test_each_kind_of_answer(w, payload, kind, given, body):
    x = w.fake.ask(1, payload=payload, kind=kind)
    w.queue.answer(x, **given)
    w.run()
    assert state(w)[0] == "delivered" and [p[2] for p in w.fake.presses] == [body]


def test_the_same_answer_delivered_again_presses_nothing(w):
    x = w.fake.ask(1)
    n = w.queue.answer(x)
    w.run()
    n["state"] = "queued"  # as if the report had been lost
    w.run()
    assert n["state"] == "delivered" and len(w.fake.presses) == 1 and len(w.fake.runs) == 1


def test_a_run_that_dies_before_reporting_presses_once(w):
    n = w.queue.answer(w.fake.ask(1))
    w.fake.after_post = lambda: setattr(w.queue, "down", True)  # the board hears nothing more of this run
    assert w.run()[0] == 1 and (n["state"], n["held_reason"]) == ("queued", "unsure")
    w.fake.after_post, w.queue.down = None, False
    w.fake.issues["OPS-1"]["status"] = "done"  # whatever happened since, it was given
    w.run()
    assert n["state"] == "delivered" and len(w.fake.presses) == 1


def test_a_run_that_dies_before_the_press_presses_in_the_next(w):
    n = w.queue.answer(w.fake.ask(1))
    n["held_reason"] = "unsure"
    w.run()
    assert n["state"] == "delivered" and len(w.fake.presses) == 1


def test_a_lost_answer_waits_and_presses_once(w):
    n = w.queue.answer(w.fake.ask(1))
    w.fake.lose_answer = True
    assert w.run()[1]["held"] == 1 and (n["state"], n["held_reason"]) == ("queued", "unsure")
    w.fake.down = True
    w.run()
    assert n["held_reason"] == "unsure"  # still not known: not forgotten
    w.fake.down = False
    w.run()
    assert n["state"] == "delivered" and len(w.fake.presses) == 1


def test_two_runs_at_once_press_once(w):
    n, codes = w.queue.answer(w.fake.ask(1)), []

    def other():
        w.fake.before_post = None
        codes.append(w.run()[0])
    w.fake.before_post = other
    w.run()
    w.run()
    assert codes == [0] and n["state"] == "delivered" and len(w.fake.presses) == 1
    assert (n["id"], "not_sent", "card_answered") not in w.queue.acks


# --- read again right before ---------------------------------------------------------------------------------------

def there(action, **body):
    return lambda w, x: w.fake.settle(x, action, body)


def end(status):
    return lambda w, x: x.update(status=status, result={"outcome": "withdrawn"})


@pytest.mark.parametrize("change, why", [
    (there("accept"), "card_answered"), (there("reject", reason="No"), "card_answered"), (end("expired"), "card_gone"), (end("cancelled"), "card_gone"),
    (lambda w, x: w.fake.cards.clear(), "card_gone"), (lambda w, x: x.update(title="Merge PR #8"), "card_changed"),
    (lambda w, x: x["payload"].update(toolAction={"version": 1}), "card_changed"), (lambda w, x: x.update(addresseeAgentId="a2"), "card_changed"),
    (lambda w, x: w.fake.agents.update(a1=("Builder", "paused")), "agent_paused"), (lambda w, x: w.fake.agents.clear(), "agent_off"),
    (lambda w, x: w.fake.issues["OPS-1"].update(status="done"), "issue_done"), (lambda w, x: w.fake.issues["OPS-1"].update(status="cancelled"), "issue_canceled"),
    (lambda w, x: w.fake.issues["OPS-1"].update(private=True), "not_on_board"), (lambda w, x: w.queue.notes[0].update(on_board=False), "not_on_board"),
    (lambda w, x: w.queue.notes[0].update(created_at=NOW - 86401), "too_old"), (lambda w, x: w.fake.refuse.update(POST=422), "refused"),
    (lambda w, x: w.fake.refuse.update(POST=403), "refused"), (lambda w, x: w.queue.notes[0].update(target="x"), "refused"),
    (lambda w, x: w.queue.notes[0].update(card_answer=None), "refused")])
def test_not_sent_and_why(w, change, why):
    x = w.fake.ask(1)
    w.queue.answer(x)
    change(w, x)
    code, _ = w.run()
    assert code == 0 and state(w) == ("not_sent", why) and w.fake.presses == [] and w.fake.runs == []


def test_what_was_answered_there_is_brought_back(w):
    x = w.fake.ask(1)
    w.queue.answer(x)
    w.fake.settle(x, "reject", {"reason": "Wait for QA"})
    w.run()
    assert w.queue.notes[0]["found"] == {"answer": "Not yet: Wait for QA", "answered_by": "human:owner", "answered_at": NOW}


def test_an_issue_no_agent_has_asks_after_the_agent_that_asked(w):
    x = w.fake.ask(1)
    w.fake.issues["OPS-1"]["agent"] = None
    w.fake.agents["a1"] = ("Builder", "paused")
    w.queue.answer(x)
    w.run()
    assert state(w) == ("not_sent", "agent_paused")


@pytest.mark.parametrize("change", [lambda w, x: x.update(acceptanceBlocker="workspace_sync_pending"), lambda w, x: w.fake.issues["OPS-1"].update(saving=True)])
def test_while_the_asking_run_saves_its_work_the_answer_waits(w, change):
    x = w.fake.ask(1)
    n = w.queue.answer(x)
    change(w, x)
    w.run()
    assert (n["state"], n["held_reason"]) == ("queued", "agent_busy") and w.fake.presses == []
    x.pop("acceptanceBlocker", None)
    w.fake.issues["OPS-1"].pop("saving", None)
    w.run()
    assert n["state"] == "delivered" and len(w.fake.presses) == 1


def test_a_refused_login_holds_and_a_dry_run_changes_nothing(w):
    n = w.queue.answer(w.fake.ask(1))
    _, out = w.run("--dry-run")
    assert out["would"] == [{"id": 1, "state": "would_send", "why": None}] and w.queue.acks == [] and w.fake.presses == []
    w.fake.refuse["POST"] = 401
    code, _ = w.run()
    assert code == 1 and n["held_reason"] == "login_refused"


def test_a_worker_that_does_not_know_answers_yet_gets_its_note_once(w):
    n = w.queue.add()
    old = Queue()
    old.notes, w.queue = w.queue.notes, old
    real = w.send
    w.send = lambda m, url, h, b=None: real(m, re.sub("&kind=answer$", "", url), h, b)
    w.run()
    assert n["state"] == "delivered" and w.posted() == ["From Loopboard: " + n["text"]]
