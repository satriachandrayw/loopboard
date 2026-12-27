"""What the owner sends to a source on the gateway (docs/gateway.md, Commands).

The gateway keeps the one line the commands wait in. The board hands a command over (`give`), and writes what became of it in
the task's history: `task.message_queued`, `_waits`, `_delivered`, `_acted` and `_not_sent`, each with the command's id. The task
page reads those lines, so it never has to ask the gateway. Nothing here knows what kind of command it is; what an answer does to
its question is in source_answers.py.
"""
import asyncio
import json

from .model import parse_ts
from .runner_queue import cut

VIA = "gateway"
GIVE_SECONDS = 10  # the page itself gives up after 15
TEXT_MAX = 1500
UNSURE = "unsure"  # the reason of a wait: it may be there already
ARRIVED = ("delivered", "acted")
_AT_TASK = "subject_type = 'task' and subject_id = ?"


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


def history_stmts(task_id, source: str, c: dict, *, now: int, actor: str | None = None, more: dict | None = None) -> list:
    """The lines of history for a command as the gateway has it: that it was given, and what became of it."""
    base = {"command": c["id"], "kind": c["kind"], "source": source, "text": cut(c.get("text"), TEXT_MAX), **(more or {})}
    if c.get("record"):
        base["record"] = c["record"]
    who = c.get("from") or "human"
    out = [_line(task_id, "task.message_queued", {**base, "by": who}, actor=actor or who.removeprefix("human:"), at=min(parse_ts(c["at"]), now))]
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
            "id": r["id"], "command": p["command"], "source": p["source"], "runner": p["source"], "kind": p["kind"],
            "target": f"{p['source']}:{p.get('record') or ''}", "pr": None, "pr_url": None, "relay": None, "task_key": task["key"], "task_summary": None,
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


def shown(p: dict) -> dict:
    """What an activity row of a command carries about it."""
    return {"kind": p["kind"], "text": p.get("text"), "source": p["source"], "runner": p["source"]}
