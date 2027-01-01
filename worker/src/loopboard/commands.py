"""What the owner sends to a source on the gateway (docs/gateway.md, What he sends).

The gateway keeps the one line the commands wait in. The board hands a command over (`give`), and writes what became of it in
the task's history: `task.message_queued`, `_waits`, `_delivered`, `_acted` and `_not_sent`, each with the command's id. The task
page reads those lines, so it never has to ask the gateway. Nothing here knows what kind of command it is; what an answer does to
its question is in source_answers.py.
"""
import asyncio
import hashlib
import json

from . import kinds
from .model import parse_ts
from .runner_queue import cut

VIA = "gateway"
GIVE_SECONDS = 10  # the page itself gives up after 15
TEXT_MAX = 1500
UNSURE = "unsure"  # the reason of a wait: it may be there already
ARRIVED = ("delivered", "acted")
_AT_TASK = "subject_type = 'task' and subject_id = ?"
# The contract's word for a command and the board's own, where they differ.
OURS = {"note": "comment"}
THEIRS = {mine: theirs for theirs, mine in OURS.items()}


def ours(kind: str) -> str:
    return OURS.get(kind, kind)


async def new_id(repo, source: str, task_id: int, c: dict) -> str:
    """The id of a command that is not an answer, worked out from what it says and how often the board gave exactly that before. So
    pressing Send again after no reply is the same command, and sending the same words again later is a new one."""
    [n] = await repo.query("select count(*) as n from source_messages where source = ? and task_id = ? and kind = ? and coalesce(record, '') = ? "
                           "and coalesce(text, '') = ?", (source, task_id, ours(c["kind"]), c.get("record") or "", c.get("text") or ""))
    said = json.dumps([source, task_id, c["kind"], c.get("record"), c.get("about"), c.get("text"), n["n"]], ensure_ascii=False)
    return "m_" + hashlib.sha256(said.encode()).hexdigest()[:24]


async def give(binding, source: str, command: dict) -> tuple[int, dict]:
    """(200, the command as the gateway keeps it), or (status, {"error", "detail"}). The same `id` again is the same command, so
    after 503, when it may be there or not, the same call is safe."""
    if binding is None:
        return 503, {"error": "no_answer", "detail": "there is no gateway"}
    try:
        got = json.loads(await asyncio.wait_for(binding.give(source, json.dumps(command, ensure_ascii=False)), GIVE_SECONDS))
        return got["status"], got["body"]
    except Exception as e:  # noqa: BLE001 - the binding raises its own types
        print(json.dumps({"level": "warn", "at": "gateway", "call": "give", "source": source, "error": f"{type(e).__name__}: {e}"[:300]}))
        return 503, {"error": "no_answer", "detail": "the gateway does not answer"}


def _line(task_id, kind: str, payload: dict, *, actor: str, at: int, again: str = "", args=()) -> tuple:
    """One line of history, once per command (and per `again`), however often the gateway tells it."""
    return ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) select ?, ?, ?, 'task', ?, ?, ? "
            f"where ? is not null and not exists (select 1 from events where {_AT_TASK} and kind = ? "
            f"and json_extract(payload, '$.command') = ?{again})",
            (at, actor, VIA, task_id, kind, json.dumps(payload, sort_keys=True), task_id, task_id, kind, payload["command"], *args))


def _row_stmt(task_id, source: str, c: dict, *, now: int) -> tuple:
    """The command's row for the lists. What the gateway told last counts; a repeat, or older news, changes nothing."""
    status, at = c.get("status", "waiting"), min(parse_ts(c["changed_at"]), now) if c.get("changed_at") else now
    acted, sent, lost = (at if yes else None for yes in (status == "acted", status in ARRIVED, status == "not_sent"))
    return ("insert into source_messages(command, source, task_id, kind, record, pr, text, created_at, rev, reason, delivered_at, acted_at, not_sent_at, reply) "
            "select ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? where ? is not null on conflict(command) do update set rev = excluded.rev, "
            "reason = excluded.reason, delivered_at = coalesce(source_messages.delivered_at, excluded.delivered_at), acted_at = excluded.acted_at, "
            "not_sent_at = excluded.not_sent_at, reply = excluded.reply where excluded.rev > source_messages.rev",
            (c["id"], source, task_id, ours(c["kind"]), c.get("record"), kinds.change_at(c.get("about")), c.get("text"), min(parse_ts(c["at"]), now), c.get("rev", 0),
             UNSURE if status == "unsure" else c.get("reason"), sent, acted, lost, c.get("reply"), task_id))


def history_stmts(task_id, source: str, c: dict, *, now: int, actor: str | None = None, more: dict | None = None) -> list:
    """The lines of history for a command as the gateway has it: that it was given, and what became of it."""
    base = {"command": c["id"], "kind": c["kind"], "source": source, "text": cut(c.get("text"), TEXT_MAX), **(more or {})}
    if c.get("record"):
        base["record"] = c["record"]
    if c.get("about"):
        base |= {"pr": kinds.change_at(c["about"]), "pr_url": c["about"]}
    who = c.get("from") or "human"
    out = [_line(task_id, "task.message_queued", {**base, "by": who}, actor=actor or who.removeprefix("human:"), at=min(parse_ts(c["at"]), now))]
    if c["kind"] != "answer":  # what became of an answer is on its question
        out.insert(0, _row_stmt(task_id, source, c, now=now))
    status, reason = c.get("status", "waiting"), c.get("reason")
    said = {**base, **{k: c[k] for k in ("evidence", "reason", "link", "ref") if c.get(k)}}
    at = min(parse_ts(c["changed_at"]), now) if c.get("changed_at") else now
    if status in ARRIVED:
        out.append(_line(task_id, "task.message_delivered", {k: v for k, v in said.items() if k != "reason"}, actor=source, at=at))
        if status == "acted":
            out.append(_line(task_id, "task.message_acted", {**said, **{k: c[k] for k in ("reply", "reply_by") if c.get(k)}}, actor=source, at=at))
            out.append(("update tasks set last_activity_at = max(last_activity_at, ?) where id = ? and changes() > 0", (at, task_id)))
    elif status == "not_sent":
        out.append(_line(task_id, "task.message_not_sent", said, actor=source, at=at))
    elif status == "unsure" or reason:
        said |= {"reason": UNSURE if status == "unsure" else reason, "rev": c["rev"]}
        out.append(_line(task_id, "task.message_waits", said, actor=source, at=at, again=" and json_extract(payload, '$.rev') >= ?", args=(c["rev"],)))
    return out


async def messages(repo, task: dict) -> list[dict]:
    """The task's commands, newest first, in the shape of the runner queue's messages, with their `source`. A question's own
    task shows the answers to it, which are written on the task the question is about."""
    rows = await repo.query(
        "select e.id, e.at, e.kind, e.payload from events e where e.subject_type = 'task' and e.kind like 'task.message_%' "
        "and json_extract(e.payload, '$.command') is not null and (e.subject_id = ?1 or exists (select 1 from tasks t join items i on i.id = t.origin_item_id "
        "join decisions d on d.source = i.source and d.external_id = i.external_id and d.answer_url is not null where t.id = ?1 "
        "and e.subject_id = d.task_id and json_extract(e.payload, '$.decision') = d.reply_code)) "
        "and e.subject_id in (select ?1 union select d.task_id from tasks t join items i on i.id = t.origin_item_id "
        "join decisions d on d.source = i.source and d.external_id = i.external_id where t.id = ?1) order by e.id", (task["id"],))
    out: dict[str, dict] = {}
    for r in rows:
        p = json.loads(r["payload"])
        m = out.setdefault(p["command"], {
            "id": r["id"], "command": p["command"], "source": p["source"], "runner": p["source"], "kind": ours(p["kind"]),
            "target": f"{p['source']}:{p.get('record') or ''}", "pr": p.get("pr"), "pr_url": p.get("pr_url"), "relay": None, "task_key": task["key"], "task_summary": None,
            "decision_code": p.get("decision"), "text": p.get("text"), "created_by": p.get("by"), "created_at": r["at"], "state": "queued",
            **dict.fromkeys(("delivered_at", "delivered_evidence", "acted_at", "acted_evidence", "reply", "reply_by", "link", "source_ref",
                             "held_reason", "held_at", "not_sent_reason", "not_sent_at", "evidence"))})
        state = r["kind"].removeprefix("task.message_")
        if state == "waits":
            if m["state"] == "queued":
                m |= {"held_reason": p["reason"], "held_at": r["at"], "evidence": p.get("evidence")}
        elif state != "queued":
            m |= {"state": state, "held_reason": None, "held_at": None, "evidence": p.get("evidence"),
                  "not_sent_reason": p.get("reason") if state == "not_sent" else None, "not_sent_at": r["at"] if state == "not_sent" else None}
            if state in ARRIVED:
                m |= {f"{state}_at": r["at"], f"{state}_evidence": p.get("evidence"), "link": p.get("link") or m["link"],
                      "source_ref": p.get("ref") or m["source_ref"]}
            if state == "acted":
                m |= {"reply": p.get("reply"), "reply_by": p.get("reply_by")}
    return sorted(out.values(), key=lambda m: (-m["created_at"], -m["id"]))


async def rows(repo, ids) -> dict[str, dict]:
    """The rows of these commands, for what their lines of history say about where they stand now."""
    if not ids:
        return {}
    return {r["command"]: r for r in await repo.query("select command, delivered_at, acted_at, reply, case when not_sent_at is not null then reason end as not_sent_reason, "
                                                      "case when delivered_at is null and not_sent_at is null then reason end as held_reason, "
                                                      "(select json_object('kind', q.kind, 'question', q.question, 'text', q.text) from question_messages q where q.command = source_messages.command) as about "
                                                      "from source_messages "
                                                      "where command in (select value from json_each(?))", (json.dumps(sorted(ids)),))}


def shown(p: dict, row: dict | None = None) -> dict:
    """What an activity row of a command carries about it."""
    now = {k: v for k, v in (row or {}).items() if k != "command"} if p["kind"] in OURS else {}
    about = now.pop("about", None)
    return {"kind": ours(p["kind"]), "text": p.get("text"), "source": p["source"], "runner": p["source"], **now, **({"about": json.loads(about)} if about else {})}
