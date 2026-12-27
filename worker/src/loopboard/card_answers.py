"""His answer to a question card, given on the board (loopboard#73; docs/design-runner-queue.md § Answers to cards).

Loopboard never calls the source. The answer closes the card's decision here and waits in the `paperclip` queue with what
to press (`card_answer`); our delivery script presses it once and says what became of it. Sent: the decision is done.
Settled there first: it takes what was answered there. Not sent: the question is open again. Only a card sent with its
`form` can be answered, in the projects PAPERCLIP_ANSWERS names; every other card stays answered at its source.
"""
import json

from . import kinds
from . import runner_queue as rq
from .cards import SEQ
from .decisions import TEXT_MAX
from .model import OPEN_CATEGORIES

ACTIONS = {"confirm": ("accept", "reject"), "questions": ("respond",)}
FULL_MAX = 1500  # his answer in words, as the task shows it; what is pressed is never cut
# Not sent, and the question is over at the source: it does not come back.
OVER = {"card_gone": "Closed at the source", "issue_done": "Its issue closed", "issue_canceled": "Its issue closed"}

# The open cards among `?` (reply codes) that take an answer here: an open Paperclip issue of the task, in a project
# switched on. With the newest answer of each that was not sent, so the question says why it is back.
OPEN_SQL = ("select d.id, d.reply_code, d.seq, d.card, d.task_id, d.target, t.key as task_key, "
            "(select json_object('reason', m.not_sent_reason, 'at', m.not_sent_at, 'text', m.text) from runner_messages m "
            "where m.decision_id = d.id and m.kind = 'answer' and m.not_sent_at is not null order by m.id desc limit 1) as not_sent "
            "from decisions d join tasks t on t.id = d.task_id join projects p on p.id = t.project_id "
            "join items i on i.source = d.source and i.task_id = d.task_id and d.target = i.source || ':' || i.external_id "
            f"where d.reply_code in (select value from json_each(?)) and d.status = 'open' and d.source = '{kinds.CARRIED}' "
            "and json_extract(d.card, '$.form') is not null and p.key in (select value from json_each(?)) "
            f"and i.filing != 'ignored' and i.status_category in ({', '.join(repr(c) for c in OPEN_CATEGORIES)})")


async def answerable(repo, codes, projects) -> dict[str, dict]:
    codes = sorted({c for c in codes if c and c.startswith("pc:")})
    if not codes or not projects:
        return {}
    return {r["reply_code"]: r for r in await repo.query(OPEN_SQL, (json.dumps(codes), json.dumps(sorted(projects))))}


def form_of(row: dict) -> dict:
    return json.loads(row["card"])["form"]


def shown_form(row: dict) -> dict:
    """The decision view's `card_form`: the form with the card's own two labels, without what only delivery needs."""
    card = json.loads(row["card"])
    form = {k: v for k, v in card["form"].items() if k != "version" and v is not None}
    if form["type"] == "confirm":
        labels = {b["id"]: b["label"] for b in card["buttons"]}
        form |= {"accept": labels.get("accept", "Confirm"), "reject": labels.get("reject", "Decline")}
    if row["not_sent"]:
        form["not_sent"] = json.loads(row["not_sent"])
    return form


async def attach(repo, views, projects) -> None:
    """Set `card_form` on each decision view that may be answered here. Switched off: no read, nothing set."""
    views = [v for v in views if v and v.get("status") == "open"]
    open_ = await answerable(repo, [v["reply_code"] for v in views], projects)
    for v in views:
        if v["reply_code"] in open_:
            v["card_form"] = shown_form(open_[v["reply_code"]])


def _picked(options, ids) -> list[str]:
    return [o["label"] for o in options or () if o["id"] in ids]


def refusal(form: dict, body) -> str | None:
    """Why the answer does not fit the card, or None. Paperclip checks again; a wrong one never waits in the queue."""
    if body.action not in ACTIONS[form["type"]]:
        return "this card takes another kind of answer"
    if body.answers and body.action != "respond" or body.options and body.action != "accept" \
            or body.reason and body.action != "reject":
        return "the answer has parts that do not belong to it"
    if body.action == "reject":
        if form.get("reason") == "required" and not body.reason:
            return "say why: this card needs a reason"
        if form.get("reason") == "no" and body.reason:
            return "this card takes no reason"
    if body.action == "accept":
        known, n = {o["id"] for o in form.get("options") or ()}, len(body.options)
        if set(body.options) - known or len(set(body.options)) != n:
            return "unknown option"
        if known and not (form.get("min") or 0) <= n <= (form["max"] if form.get("max") is not None else len(known)):
            return "too few or too many options"
    if body.action == "respond":
        questions = {q["id"]: q for q in form["questions"]}
        given = {a.question: a for a in body.answers}
        if len(given) != len(body.answers) or set(given) - set(questions):
            return "unknown question"
        for a in body.answers:
            q = questions[a.question]
            if set(a.options) - {o["id"] for o in q["options"]} or len(set(a.options)) != len(a.options):
                return "unknown option"
            if a.text and not q["other"]:
                return "this question only takes its own options"
            if q["mode"] != "multi" and len(a.options) + bool(a.text) > 1:
                return "this question takes one answer"
            if not a.options and not a.text:
                return "an empty answer"
        if any(q["required"] and i not in given for i, q in questions.items()) or not given:
            return "answer every required question"
    return None


def words(card: dict, body) -> str:
    """The answer in the card's own words, as the connector words one that was given at the source."""
    form = card["form"]
    if body.action != "respond":
        label = shown_form({"card": json.dumps(card), "not_sent": None})[body.action]
        more = ", ".join(_picked(form.get("options"), body.options)) or body.reason
        return f"{label}: {more}" if more else label
    said, given = [], {a.question: a for a in body.answers}
    for q in form["questions"]:
        if (a := given.get(q["id"])) is not None:
            said += _picked(q["options"], a.options) + ([a.text] if a.text else [])
    return ", ".join(said)


def answer_stmts(row: dict, body, *, who: str, actor: str, now: int) -> list:
    """The decision answered, its event, the queued message and the task's event: each only when the one before it
    changed a row, so a second click or a stale page queues nothing."""
    card = json.loads(row["card"])
    text = words(card, body)
    press = {"id": card["id"], "version": card["form"]["version"], "kind": card["kind"], "url": card["url"], "action": body.action,
             "options": body.options, "reason": body.reason, "answers": [a.model_dump() for a in body.answers]}
    return [
        (f"update decisions set status = 'answered', answer = ?, answered_by = ?, answered_via = '{kinds.ON_BOARD}', answered_at = ?, "
         f"status_at = ?, updated_at = ?, seq = {SEQ} where id = ? and status = 'open' and seq = ?",
         (rq.cut(text, TEXT_MAX), who, now, now, now, row["id"], body.expected_seq)),
        ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
         f"select ?, ?, ?, '{kinds.ON_BOARD}', 'decision.answered', ? where changes() > 0",
         (row["id"], now, actor, json.dumps({"action": body.action, "expected_seq": body.expected_seq,
                                             "who": who.removeprefix("human:")}, sort_keys=True))),
        ("insert into runner_messages(runner, kind, task_id, decision_id, target, text, card_answer, created_by, created_at) "
         "select ?, 'answer', ?, ?, ?, ?, ?, ?, ? where changes() > 0",
         (kinds.CARRIED, row["task_id"], row["id"], row["target"], rq.cut(text, FULL_MAX), json.dumps(press, sort_keys=True), who, now)),
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "select ?, ?, 'api', 'task', ?, 'task.message_queued', json_object('kind', 'answer', 'message', "
         "(select max(id) from runner_messages where decision_id = ?), 'runner', ?, 'target', ?) where changes() > 0",
         (now, actor, row["task_id"], row["id"], kinds.CARRIED, row["target"])),
        rq.moved_stmt(row["task_id"], now, guard=True),
    ]


def settle_stmts(m: dict, state: str, *, reason: str | None = None, found=None, actor: str, now: int) -> list:
    """What the delivery's word does to the question, after the message row took it. Only while this message is the
    question's newest answer, took that state, and nothing else closed the question since."""
    if state == "delivered":
        new = {"status": "done", "outcome_evidence": f"Answered on its card in {kinds.named(kinds.CARRIED)}"}
    elif reason == "card_answered":
        new = {"status": "done", "outcome_evidence": f"Answered in {kinds.named(kinds.CARRIED)} first", "answer": found.answer,
               "answered_by": found.answered_by, "answered_at": found.answered_at or now, "answered_via": None}
    else:
        over = OVER.get(reason or "")
        new = {"status": "moot" if over else "open", "outcome_evidence": over, "answer": None, "answered_by": None,
               "answered_at": None, "answered_via": None}
    sets = "".join(f"{k} = ?, " for k in new)
    if reason == "card_changed":  # what he saw is not what is asked now: no buttons until the sync brought the new text
        sets += "card = json_remove(card, '$.form'), "
    column = "delivered_at" if state == "delivered" else "not_sent_at"
    return [
        (f"update decisions set {sets}status_at = ?, updated_at = ?, seq = {SEQ} where id = ? and status = 'answered' "
         f"and answered_via = '{kinds.ON_BOARD}' and exists (select 1 from runner_messages m where m.id = ? "
         f"and m.{column} is not null and m.id = (select max(id) from runner_messages where decision_id = decisions.id))",
         (*new.values(), now, now, m["decision_id"], m["id"])),
        ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
         "select ?, ?, ?, 'api', 'decision.updated', ? where changes() > 0",
         (m["decision_id"], now, actor, json.dumps({"from": "answered", "status": new["status"], **({"reason": reason} if reason else {})},
                                                   sort_keys=True))),
    ]


async def expire(repo, *, now: int) -> int:
    """An answer nobody delivered for a day is not sent any more, and its question is open again (cron). One that may
    have been pressed (`unsure`) waits for the script's word."""
    waits = "delivered_at is null and acted_at is null and not_sent_at is null"
    late = await repo.query(f"select id, task_id, decision_id from runner_messages where runner = ? and kind = 'answer' and {waits} "
                            "and coalesce(held_reason, '') != ? and created_at < ?", (kinds.CARRIED, rq.UNSURE, now - rq.NOTE_MAX_AGE))
    for m in late:
        await repo.batch([
            (f"update runner_messages set not_sent_at = ?, not_sent_reason = 'too_old' where id = ? and {waits}", (now, m["id"])),
            rq.event_stmt(m["task_id"], "task.message_not_sent", {"message": m["id"], "reason": "too_old"}, actor="cron", via="cron",
                          now=now, guard=True),
            *settle_stmts(m, "not_sent", reason="too_old", actor="cron", now=now)])
    return len(late)
