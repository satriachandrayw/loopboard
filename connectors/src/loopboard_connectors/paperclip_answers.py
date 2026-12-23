"""Press the owner's answer on the agent's own card in Paperclip, once (docs/design-runner-queue.md § Answers to cards,
loopboard#73). Part of the notes script (`paperclip_notes`), with its own switch: `[paperclip_notes] answers = true`.

Paperclip takes no request id for an answer, so "once" rests on three things. The card is read again right before, and only
a pending card that is still the one he saw is answered. Paperclip itself takes one answer per card and refuses a second.
And before the press the board is told it is about to happen (`held`, `unsure`): a run that finds his very answer on the
card knows by that whether an earlier run gave it, or he did in Paperclip.
"""
from __future__ import annotations

import re
from typing import Callable

from . import paperclip_cards as cards
from .paperclip import UUID

ANSWERED = ("accepted", "rejected", "answered")
SOURCE_REF = re.compile(rf"({UUID})@(\S{{10,40}})")


def body_of(ans: dict) -> dict:
    """What Paperclip's route for this answer takes."""
    if ans["action"] == "accept":
        return {"selectedOptionIds": ans["options"]} if ans["kind"] == "request_checkbox_confirmation" else {}
    if ans["action"] == "reject":
        return {"reason": ans["reason"]} if ans.get("reason") else {}
    return {"answers": [{"questionId": a["question"], "optionIds": a["options"], **({"otherText": a["text"]} if a.get("text") else {})}
                        for a in ans["answers"]]}


def allowed_body(action: str, body) -> bool:
    """The exact shapes `body_of` makes; `rememberAction` and `selectedClientKeys`, which grant and create, are none."""
    if not isinstance(body, dict):
        return False
    if action == "accept":
        ids = body.get("selectedOptionIds", [])
        return set(body) <= {"selectedOptionIds"} and isinstance(ids, list) and all(isinstance(i, str) for i in ids)
    if action == "reject":
        return set(body) <= {"reason"} and isinstance(body.get("reason", ""), str)
    return set(body) == {"answers"} and isinstance(body["answers"], list) and bool(body["answers"]) and all(
        isinstance(a, dict) and {"questionId", "optionIds"} <= set(a) <= {"questionId", "optionIds", "otherText"} for a in body["answers"])


def _same_text(a, b) -> bool:
    def words(v):
        return " ".join(str(v or "").replace("\\n", " ").split())  # Paperclip turns a typed `\\n` into a line break
    return words(a) == words(b)


def is_his(ans: dict, x: dict) -> bool:
    """The card is answered with exactly this answer (by whom, it does not say)."""
    r = x.get("result") if isinstance(x.get("result"), dict) else {}
    if ans["action"] == "accept":
        return x.get("status") == "accepted" and set(r.get("selectedOptionIds") or ()) == set(ans["options"])
    if ans["action"] == "reject":
        return x.get("status") == "rejected" and _same_text(r.get("reason"), ans.get("reason"))
    given = {a.get("questionId"): a for a in r.get("answers") or () if isinstance(a, dict)}
    return x.get("status") == "answered" and set(given) == {a["question"] for a in ans["answers"]} and all(
        set(given[a["question"]].get("optionIds") or ()) == set(a["options"]) and _same_text(given[a["question"]].get("otherText"), a.get("text"))
        for a in ans["answers"])


def well_formed(note: dict) -> bool:
    a = note.get("card_answer")
    return isinstance(a, dict) and re.fullmatch(UUID, str(a.get("id"))) is not None and a.get("action") in ("accept", "reject", "respond") \
        and isinstance(a.get("version"), str) and isinstance(a.get("options"), list) and isinstance(a.get("answers"), list)


def deliver(note: dict, row: dict, *, why_not: Callable[[], tuple[str, str] | None], again: Callable[[], dict | None],
            claim: Callable[[], bool], press: Callable[[str, str, str, dict], dict | None], names: Callable[[], dict],
            human: str, users, dry: bool = False) -> tuple[str, str, dict] | None:
    """One answer -> the ack that says what became of it, or None when there is nothing to say (another run settled it).

    `row` is the issue as Paperclip has it now, with its cards. `again` reads the message once more, `claim` tells the
    board that the press is about to happen (False: the message no longer waits), `press` does it."""
    ans, issue = note["card_answer"], row["issue"]
    x = next((c for c in row["interactions"] if isinstance(c, dict) and c.get("id") == ans["id"]), None)

    def sent(x: dict, evidence: str):
        return "delivered", evidence, {"source_ref": f"{issue['id']}@{x.get('resolvedAt')}", **({"link": ans["url"]} if ans.get("url") else {})}
    if x is not None and x.get("status") != "pending":
        if is_his(ans, x):
            now = again()
            if now is None:
                return None
            if now.get("held_reason") == "unsure":
                return sent(x, "the card already had this answer from an earlier run")
        there = cards.settled(x, human=human, users=users, names=names())
        if there.get("answer"):
            return "not_sent", "the card was answered in Paperclip first", {
                "reason": "card_answered", "found": {k: v for k, v in there.items() if k != "id"}}
        if issue["status"] not in ("done", "cancelled"):
            return "not_sent", "the card was withdrawn or replaced", {"reason": "card_gone"}
    no = why_not()
    if no is not None:
        return "not_sent", no[1], {"reason": no[0]}
    if x is None:
        return "not_sent", "the card is not on the issue", {"reason": "card_gone"}
    if cards.form(x) is None or cards.version(x) != ans["version"] or not cards.for_him(x, users):
        return "not_sent", "the card is not the one he answered any more", {"reason": "card_changed"}
    if ans["action"] == "accept" and x.get("acceptanceBlocker"):
        return "held", "the asking run is still saving its work", {"reason": "agent_busy"}
    if dry:
        return "would_send", ans["action"], {}
    if not claim():
        return None
    done = press(issue["id"], ans["id"], ans["action"], body_of(ans))
    if isinstance(done, dict) and done.get("id") == ans["id"] and is_his(ans, done):
        return sent(done, "answered on the card")
    # Paperclip took the call and shows something else: the next run reads the card and says what it is.
    return "held", "Paperclip did not confirm the answer", {"reason": "unsure"}
