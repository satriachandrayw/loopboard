"""The owner's answer to a question of a gateway source, given on the board (docs/gateway.md, Answers).

A question that came with a `form`, from a source that declared `answer`, is answered with the same form as a question card
(card_answers.py has its rules). The gateway takes the answer first, under an id worked out from the question and the try, so a
second press or a try after no reply is the same answer. Then the question reads as answered here. What the connector reports
closes it for good, or opens it again with the reason. Until then a change of the question at its source waits in `said`.

Two answers can't both count: a report moves the question only when it is about its newest answer, or when nothing newer was
given. The gateway tells outcomes with everything the answer said, so a board that failed right after giving it still learns it.
"""
import hashlib
import json

from . import ask_tasks, card_answers, commands, kinds
from .cards import SEQ
from .decisions import CONTEXT_MAX, OPTIONS_MAX, TEXT_MAX
from .model import OPEN_CATEGORIES, parse_ts
from .recompute import recompute_epics
from .runner_queue import cut

LIVE = ("waiting", "unsure")  # given, and nobody knows yet that it ended
TRIES = 4
# Not sent, and the question is over at its source: it does not come back.
OVER = ("question_gone", "record_done", "record_canceled", "record_not_found")
OWN_TASK = f"(select t.id from tasks t where {ask_tasks.MIRROR})"
ROW = (f"select d.*, coalesce(d.task_id, {OWN_TASK}) as history_task, i.status_category, i.filing, "
       "(select commands from source_commands c where c.source = d.source) as declared "
       "from decisions d left join items i on i.source = d.source and i.external_id = d.external_id where d.answer_url is not null and ")


def _json(text) -> dict:
    return json.loads(text) if text else {}


def in_flight(d: dict) -> bool:
    """Its answer was given here and is on its way."""
    return d["status"] == "answered" and d["answered_via"] == kinds.ON_BOARD and _json(d.get("sent")).get("state") in LIVE


# --- the form ---

def card(d: dict) -> dict | None:
    """The question's form in the shape of a question card's, or None when it can't be answered here now."""
    said, sent = _json(d["said"]), _json(d["sent"])
    form = said.get("form")
    if d["status"] != "open" or not form or said.get("status") != "open" or "answer" not in json.loads(d["declared"] or "[]") \
            or d["status_category"] not in OPEN_CATEGORIES or d["filing"] == "ignored":
        return None
    if sent.get("reason") == "question_changed" and sent.get("version") == form["version"]:
        return None  # what he saw is not what is asked now: no choices until the source sent the new question
    if form["type"] == "confirm":
        out = {k: form.get(k) for k in ("reason", "reason_label", "min", "max")} | {"options": form.get("tick"), "selected": form.get("ticked")}
    else:
        out = {"questions": [{"id": q["id"], "prompt": q["prompt"], "note": q.get("note"), "required": bool(q.get("required")), "mode": q["mode"],
                              "options": q.get("options") or [], "other": bool(q.get("other")) or q["mode"] == "text"} for q in form["questions"]]}
    out |= {"type": form["type"], "version": form["version"], "cut": form.get("cut") or None, "pick": said.get("pick")}
    return {"id": d["external_id"], "buttons": said.get("options") or [], "form": out}


def not_sent(d: dict) -> dict | None:
    sent = _json(d["sent"])
    if d["status"] != "open" or sent.get("state") != "not_sent":
        return None
    return {"reason": sent["reason"], "at": sent["ended_at"], "text": sent["text"], **({"evidence": sent["evidence"]} if sent.get("evidence") else {})}


async def attach(repo, views, enabled: bool) -> None:
    """Set `card_form` on each open question of a gateway source that may be answered here, and `not_sent` on one whose last
    answer did not go. No read when there is none."""
    views = {v["reply_code"]: v for v in views if v and v.get("status") == "open" and (v.get("answer_at") or {}).get("gateway")}
    if not views or not enabled:
        return
    for d in await repo.query(ROW + "d.reply_code in (select value from json_each(?))", (json.dumps(sorted(views)),)):
        v, back = views[d["reply_code"]], not_sent(d)
        if back:
            v["not_sent"] = back
        if c := card(d):
            v["card_form"] = card_answers.shown_form({"card": json.dumps(c), "not_sent": json.dumps(back) if back else None})


# --- giving it ---

async def question(repo, code: str) -> dict | None:
    return await repo.first(ROW + "d.reply_code = ?", (code,))


def command(d: dict, c: dict, body, *, who: str, task: dict | None) -> dict:
    """What the connector gets: the choice by its ids, and in words. The id is the question's, its form's and the try's."""
    n = _next(_json(d["sent"]))
    answer = {"form_version": c["form"]["version"], "action": body.action}
    if body.action == "accept" and body.options:
        answer["ticked"] = body.options
    if body.action == "reject" and body.reason:
        answer["reason"] = body.reason
    if body.action == "respond":
        answer["questions"] = [{"id": a.question, **({"options": a.options} if a.options else {}), **({"text": a.text} if a.text else {})} for a in body.answers]
    out = {"id": "a_" + hashlib.sha256(f"{d['source']} {d['external_id']} {c['form']['version']} {n}".encode()).hexdigest()[:24],
           "kind": "answer", "from": who, "record": d["external_id"], "text": cut(card_answers.words(c, body), commands.TEXT_MAX), "answer": answer}
    return out | ({"task": task} if task else {})


def _next(sent: dict) -> int:
    return sent.get("n", 0) + (sent.get("state") not in LIVE)


def _record(c: dict, n: int, **more) -> dict:
    """What the board keeps of the question's newest answer."""
    return {"id": c["id"], "n": n, "at": parse_ts(c["at"]), "text": c.get("text") or "", "version": (c.get("answer") or {}).get("form_version"),
            "state": "waiting", "rev": 0, **more}


def _his(c: dict) -> dict:
    return {"answer": cut(c.get("text"), TEXT_MAX), "answered_by": c.get("from"), "answered_via": kinds.ON_BOARD, "answered_at": parse_ts(c["at"])}


def _change(d: dict, new: dict, *, now: int, event: dict | None, actor: str, via: str, kind="decision.updated", guard="seq = ?", args=None) -> list:
    """The question's row, then its event when the row changed."""
    if "status" in new:
        new = {**new, "status_at": now}
    out = [(f"update decisions set {', '.join(f'{k} = ?' for k in new)}, updated_at = ?, seq = {SEQ} where id = ? and {guard}",
            (*new.values(), now, d["id"], *(args if args is not None else (d["seq"],))))]
    if event is not None:
        out.append(("insert into decision_events(decision_id, at, actor, via, kind, payload) select ?, ?, ?, ?, ?, ? where changes() > 0",
                    (d["id"], now, actor, via, kind, json.dumps(event, sort_keys=True))))
    return out


async def handed_over(repo, d: dict, c: dict, *, actor: str, now: int) -> None:
    """The gateway has the answer `c`: the question is answered, unless something closed it, or the answer ended, in this moment."""
    sent = _record(c, _next(_json(d["sent"])))
    await repo.batch([
        *_change(d, {"status": "answered", **_his(c), "sent": json.dumps(sent)}, now=now, actor=actor, via=kinds.ON_BOARD, kind="decision.answered",
                 event={"command": c["id"], "who": actor}, guard="status = 'open' and coalesce(json_extract(sent, '$.id'), '') != ?", args=(c["id"],)),
        *commands.history_stmts(d["history_task"], d["source"], c, now=now, actor=actor, more={"decision": d["reply_code"]}),
        ("update tasks set last_activity_at = max(last_activity_at, ?) where id = ?", (now, d["history_task"])),
        *ask_tasks.task_stmts(d["reply_code"], actor=actor, via="api", now=now)])
    await _epics(repo, d, actor=actor, now=now)


async def _epics(repo, d: dict, *, actor: str, now: int) -> None:
    row = await repo.first(f"select {ask_tasks.MIRROR_EPIC} from decisions d where d.id = ?", (d["id"],))
    if row and row["mirror_epic_id"]:
        await recompute_epics(repo, {row["mirror_epic_id"]}, actor=actor, via=commands.VIA, now=now)


# --- what became of it ---

def _place(d: dict) -> str:
    return kinds.called(d["source"])


def _arrived(d: dict) -> str:
    return kinds.words(d).answered or f"Answered in {_place(d)}"


def _closed_there(d: dict, said: dict) -> dict:
    """The question as its source closed it, instead of his answer from here."""
    at = {k: parse_ts(said[k]) if said.get(k) else None for k in ("answered_at",)}
    return {"status": said["status"], "answer": cut(said.get("answer"), TEXT_MAX), "answered_by": said.get("answered_by"),
            "answered_via": kinds.stored_via(said.get("answered_via")), "answered_at": at["answered_at"],
            "outcome_evidence": cut(said.get("outcome"), TEXT_MAX) or (f"Answered in {_place(d)}" if said.get("answer") else f"Closed in {_place(d)}")}


def _asked_now(d: dict, said: dict) -> dict:
    """The question as its source asks it now, for one that opens again."""
    from .gateway import option_words
    if said.get("status") != "open":
        return {}
    words = option_words(said)
    return {"question": said["text"], "answer_how": said.get("how_to_answer") or d["answer_how"], "options": json.dumps(list(words.values())[:OPTIONS_MAX]),
            "pick": words.get(said.get("pick")), "context": cut(said.get("details"), CONTEXT_MAX) or d["context"], "optional": int(bool(said.get("optional")))}


def outcome(d: dict, c: dict) -> tuple[dict, dict | None] | None:
    """(the question's new values, its event) for what the gateway says of the answer `c`; None when it moves nothing."""
    said, sent, place = _json(d["said"]), _json(d["sent"]), _place(d)
    mine, arrived, reason = sent.get("id") == c["id"], c["status"] in commands.ARRIVED, c.get("reason")
    if sent and not mine and parse_ts(c["at"]) <= sent["at"]:  # not his newest answer
        if not arrived:
            return None
        if d["status"] == "open":  # it was thought lost, and he gave no other: it counts after all
            return ({"status": "done", **_his(c), "outcome_evidence": _arrived(d)}, {"command": c["id"]})
        if in_flight(d):  # the newer one will find the question answered; this is the answer that stands there
            return ({"said": json.dumps({**said, "status": "answered", "answer": c.get("text"), "answered_by": c.get("from"), "answered_at": c["at"]})}, None)
        return None
    if mine and c["rev"] <= sent["rev"]:
        return None
    new = _record(c, sent["n"] if mine else _next(sent), state=c["status"], rev=c["rev"], reason=commands.UNSURE if c["status"] == "unsure" else reason,
                  evidence=c.get("evidence"), ended_at=parse_ts(c["changed_at"]))
    keep = {"sent": json.dumps(new)}
    # The question is this answer's: closed by it here, or open while the board never wrote down that it was given.
    held = d["status"] == "answered" and d["answered_via"] == kinds.ON_BOARD and mine
    if not held and d["status"] != "open":
        return keep, None  # settled at its source meanwhile
    if arrived:
        return ({**keep, "status": "done", **_his(c), "outcome_evidence": _arrived(d)}, {"command": c["id"], "evidence": c.get("evidence")})
    closed = said.get("status") not in (None, "open")
    if c["status"] in LIVE:
        if c["status"] == "unsure" and closed:
            return ({**keep, **_closed_there(d, said)}, {"reason": "closed at its source"})
        return ({**keep, **({} if held or mine else {"status": "answered", **_his(c)})}, None if held or mine else {"command": c["id"]})
    none = dict.fromkeys(("answer", "answered_by", "answered_via", "answered_at", "outcome_evidence"))
    if closed:
        back = _closed_there(d, said)
    elif reason == "already_answered":  # the record with that answer is on its way, or never comes
        back = {**none, "status": "answered", "outcome_evidence": f"Answered in {place} first"}
    elif reason in OVER:
        back = {**none, "status": "moot", "outcome_evidence": f"Closed in {place}"}
    else:
        back = {**none, "status": "open", **_asked_now(d, said)}
    return {**keep, **back}, {"command": c["id"], "reason": reason}


async def _use(repo, source: str, c: dict, now: int) -> None:
    if c["kind"] != "answer" or not c.get("record"):
        task = await repo.first("select task_id as id from source_messages where command = ?", (c["id"],)) or await repo.first(
            "select id from tasks where key = ?", ((c.get("task") or {}).get("key"),))
        if task:
            await repo.batch(commands.history_stmts(task["id"], source, c, now=now))
        return
    for _ in range(TRIES):
        d = await repo.first(ROW + "d.source = ? and d.external_id = ? order by d.id limit 1", (source, c["record"]))
        if d is None:
            return  # a question the board never had: nothing to say it on
        moved = outcome(d, c)
        change = []
        if moved:
            new, event = moved
            if event is not None and "status" in new:
                event = {"from": d["status"], "status": new["status"], **{k: v for k, v in event.items() if v}}
            change = _change(d, new, now=now, event=event, actor=source, via=commands.VIA)
        done = await repo.batch([*change, *commands.history_stmts(d["history_task"], source, c, now=now, more={"decision": d["reply_code"]}),
                                 *ask_tasks.task_stmts(d["reply_code"], actor=source, via=commands.VIA, now=now),
                                 *ask_tasks.words_stmts([d["reply_code"]], actor=source, via=commands.VIA, now=now)])
        if not change or done[0] != 0:  # 0: the question moved since it was read, so think again
            await _epics(repo, d, actor=source, now=now)
            return
    raise RuntimeError("the question keeps moving")


async def take_outcomes(repo, body: dict, *, now: int) -> dict:
    """What the gateway says became of commands. `used`: those the board has now; the gateway tells the others again."""
    used = []
    for c in body["commands"]:
        try:
            await _use(repo, body["source"], c, now)
            used.append(c["id"])
        except Exception as e:  # noqa: BLE001 - one never stops the ones beside it
            print(json.dumps({"level": "error", "at": "gateway", "source": body["source"], "command": c.get("id"), "error": f"{type(e).__name__}: {e}"[:500]}))
    return {"used": used}


# --- a record of the question arrives ---

def received(d: dict | None, q: dict, *, source: str, now: int) -> tuple[dict, list]:
    """(the question as the record's own rules may use it, more statements). While his answer is on its way, or once it arrived,
    a record that does not know of it changes nothing that is shown."""
    if d is None:
        return q, []
    his = {"answer": d["answer"], "answered_by": d["answered_by"] or "human", "answered_via": "board"}
    quiet = {k: v for k, v in q.items() if k not in ("outcome", "answer", "answered_at", "closed_at")} | {k: v for k, v in his.items() if v}
    if in_flight(d):
        if _json(d["sent"])["state"] == "unsure" and q["status"] != "open":  # nobody else may ever say whether it arrived
            new = _closed_there(d, q)
            return {**quiet, "status": "answered"}, _change(d, new, now=now, actor=source, via=commands.VIA, event={"from": "answered", "status": new["status"]},
                                                            guard="status = 'answered'", args=())
        return {**quiet, "status": "answered"}, []
    if d["status"] == "done" and _json(d["sent"]).get("state") in commands.ARRIVED:
        more = []
        if q["status"] in ("done", "failed") and q.get("outcome") and (q["status"], q["outcome"]) != ("done", d["outcome_evidence"]):
            # What came of acting on his answer.
            more = _change(d, {"status": q["status"], "outcome_evidence": cut(q["outcome"], TEXT_MAX)}, now=now, actor=source, via=commands.VIA,
                           event={"from": "done", "status": q["status"], "outcome_evidence": q["outcome"]}, guard="status = 'done'", args=())
        return {**quiet, "status": "done", "outcome": d["outcome_evidence"]}, more
    return q, []


GONE = ("update decisions set said = json_set(coalesce(said, '{}'), '$.status', 'moot', '$.outcome', 'Gone from its source') "
        "where source = ? and external_id in (select value from json_each(?)) and status = 'answered' and json_extract(sent, '$.state') in ('waiting', 'unsure')")
