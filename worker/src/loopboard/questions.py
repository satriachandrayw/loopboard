"""Answering a question in words on the board (loopboard#130; docs/api.md, "Answering a question in words").

A question with a D-code is answered on its decision (routes/decisions.py). Every other question he is asked in words is
answered here: one stored on a task or an epic, and one the board works out from a blocked or finished record. The answer goes
as a note (`comment`) to the agent responsible, by the roads a nudge already takes: the queue of the record that owns the work,
the gateway, or its issue. With no such road it goes to the task itself (`task:<KEY>`), which the front-desk agent reads and
hands on.

Each message is a row of `question_messages`. An `answer` takes the question off the board at once and makes the task wait on
that agent; when it turns out not to have arrived, `settle` opens the question again. An `ask` changes nothing else.
"""
import json

from . import commands, kinds, reads
from . import runner_queue as rq
from .derive import answered_state, live_links
from .redact import redact
from .recompute import recompute_epics

TEXT_MAX = 1000
STORED = ("question", "answer_how", "reply_code", "ask_kind")


def _agent(who) -> str | None:
    who = str(who or "")
    return (who.removeprefix("agent:").strip() or None) if who.startswith("agent:") else None


# --- what is asked, and who gets what he says ---

def reason(s: dict) -> str | None:
    """Why the record behind the question stopped, in its own words, when the question does not say it."""
    said = ((s["item"] or {}).get("next_step") or "").strip()
    return said if said and said != s["ask"]["question"] else None


async def subject(repo, table: str, key: str, now: int) -> dict | None:
    """The task or epic with what it asks him in words: `{table, id, key, title, goal, owner, epic_id, closed, ask, choices, item, links, row}`.
    `ask` is the question as its page shows it, None when it asks nothing in words."""
    if table == "epics":
        e = await repo.first("select * from epics where key = ?", (key,))
        if e is None:
            return None
        a = reads.epic_ask(e)
        if await reads.has_decision(repo, a):
            a = None
        if a and not a["auto"]:
            a = {**a, "stored": {k: e[k] for k in (*STORED[:3], "waiting_on")}}
        return {"table": table, "id": e["id"], "key": e["key"], "title": e["title"], "goal": e["goal"], "owner": e["owner"], "epic_id": e["id"],
                "waiting_on": e["waiting_on"], "closed": e["manual_column"] == "canceled", "ask": a, "choices": [], "item": None, "links": []}
    rows = await reads.load_tasks(repo, keys=[key], with_parked=False, with_pending=True)
    if not rows:
        return None
    row = rows[0]
    t = row["task"]
    a = await reads.own_ask(repo, row, now)
    if a and not a["auto"]:
        a = {**a, "stored": {k: t[k] for k in (*STORED, "waiting_on")}}
    return {"table": table, "id": t["id"], "key": t["key"], "title": t["summary"], "goal": t["goal"], "owner": t["owner"], "epic_id": t["epic_id"],
            "waiting_on": t["waiting_on"], "closed": row["derived"].status not in reads.OPEN_TASK, "ask": a, "choices": (a or {}).get("choices") or [],
            "item": reads.asked_item(row["items"], a), "links": await rq.task_links(repo, t), "origin": t["origin_item_id"]}


def route(s: dict, *, front_desk: str, agents: dict[str, str] | None, notes: bool) -> dict | None:
    """Who gets what he writes: `{agent, through, waits, runner, target, record?, source?}`. `agent` is the one responsible (None: nobody has
    the task), `through` the front-desk agent when it reads the message first. None when nothing carries it.
    `waits` is who an answered task waits on: the agent responsible, or the front desk while the board can't reach that agent itself.
    `agents`: BUMP_AGENTS; None means that the front desk takes no message about a task itself. `notes`: the task's project takes
    notes on its issues."""
    named = _agent(s["owner"]) or _agent(s["waiting_on"])
    owner = rq.owner_of(s["links"], s.get("origin"))
    if owner["runner"] and (owner.get("declared") is None or "note" in owner["declared"]):
        mine = next((i for i in s["links"] if (kinds.queue_target(i) or f"{i['source']}:{i.get('record') or i['external_id']}") == owner["target"]), {})
        who = _agent(mine.get("owner")) or named or owner["runner"]
        return {"agent": who, "through": None, "waits": who,
                **{k: owner[k] for k in ("runner", "target", "source", "record") if owner.get(k) and (k in ("runner", "target") or owner.get("declared") is not None)}}
    note = rq.note_of(s["links"], owner, s.get("origin")) if notes else None
    if note and note["agent"] and not note["closed"]:
        return {"agent": note["agent"], "through": None, "waits": note["agent"], "runner": note["runner"], "target": note["target"]}
    if agents is None:
        return None
    agent = working_agent(s["links"]) or named
    if agent and agent.lower() == front_desk:
        agent = None
    return {"agent": agent, "through": front_desk, "waits": agent if agent and agents.get(agent.lower()) in kinds.RUNNERS else front_desk,
            "runner": kinds.FALLBACK, "target": f"{rq.TASK_TARGET}{s['key']}"}


def working_agent(links: list[dict]) -> str | None:
    """The agent that has the open work behind the task, as its source says."""
    mine = [i for i in live_links(links) if kinds.agent_work(i) and i["status_category"] not in rq.CLOSED and _agent(i.get("owner"))]
    return _agent(max(mine, key=lambda i: (i["last_activity_at"], i["id"]))["owner"]) if mine else None


def message(s: dict, kind: str, question: str, code: str | None, text: str, to: dict, *, base: str) -> str:
    """What the agent reads. It can act on it without looking anything up."""
    page = f"{base.rstrip('/')}/#/{'epic' if s['table'] == 'epics' else 'task'}/{s['key']}"
    what = "epic" if s["table"] == "epics" else "task"
    lines = ["The owner answered a question on Loopboard." if kind == "answer" else
             "The owner writes about an open question on Loopboard. This is not the answer: the question stays open.",
             f"Question{f' ({code})' if code else ''}: {question}", *([f"Why it stopped: {why}"] if s["item"] and (why := reason(s)) else []), f"{'Answer' if kind == 'answer' else 'Message'}: {text}",
             f"{what.capitalize()}: {s['key']}, {s['title']}", *([f"Goal: {rq.cut(' '.join(s['goal'].split()), 300)}"] if s["goal"] else []), f"Page: {page}"]
    if to["through"] and to["agent"]:
        lines.append(f"Hand this to {to['agent']}, the agent responsible for this {what}.")
    elif to["through"]:
        lines.append(f"No agent has this {what} yet: hand this to the agent that should do it.")
    lines.append("Carry on with the work, and reply here with what you did." if kind == "answer" else "Reply here: the owner reads your reply under the question.")
    return "\n".join(lines)


# --- sending ---

def _asked_still(s: dict, kind: str, question: str) -> tuple[str, tuple]:
    """Whether the question is still open, as SQL, so a second tap or a stale page answers nothing twice."""
    if kind == "ask":
        return "1 = 1", ()
    if s["ask"]["auto"]:
        i = s["item"]
        return ("not exists (select 1 from question_messages where task_id = ? and item_id = ? and kind = 'answer' and seen = ? and returned_at is null)",
                (s["id"], i["id"], answered_state(i)))
    return f"exists (select 1 from {s['table']} where id = ? and question = ?)", (s["id"], question)


def stmts(s: dict, kind: str, question: str, code: str | None, text: str, to: dict, *, full: str, who: str, actor: str, now: int,
          command: str | None = None) -> list:
    """The row, the queued message, and for an answer the question off the board and the new waiter: each only when the one before
    it changed a row."""
    sid, col = s["id"], "epic_id" if s["table"] == "epics" else "task_id"
    answer, item = kind == "answer", s["item"] if kind == "answer" and s["ask"]["auto"] else None
    waits = f"agent:{to['waits']}" if answer else None
    was = s["ask"]["stored"] if answer and not s["ask"]["auto"] else None
    still, args = _asked_still(s, kind, question)
    newest = f"(select max(id) from question_messages where {col} = ?)"
    out = [(f"insert into question_messages({col}, kind, question, reply_code, text, agent, through, command, created_by, created_at, waits_on, was, item_id, seen) "
            f"select ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? where {still}",
            (sid, kind, question, code, text, to["agent"], to["through"], command, who, now, waits, json.dumps(was) if was else None,
             item and item["id"], item and answered_state(item), *args))]
    payload = {"kind": "comment", "runner": to["runner"], "target": to["target"]}
    if command is None:
        out += [("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) select ?, 'comment', ?, ?, ?, ?, ? where changes() > 0",
                 (to["runner"], None if col == "epic_id" else sid, to["target"], full, who, now)),
                (f"update question_messages set message_id = (select max(id) from runner_messages) where id = {newest} and changes() > 0", (sid,))]
    if answer:
        clear = "question = null, answer_how = null, reply_code = null, " + ("" if col == "epic_id" else "ask_kind = null, ") if was else ""
        out.append((f"update {s['table']} set {clear}waiting_on = ?, last_activity_at = ?, updated_at = ? where id = ? and changes() > 0", (waits, now, now, sid)))
    else:
        out.append((f"update {s['table']} set last_activity_at = ? where id = ? and changes() > 0", (now, sid)))
    # The gateway writes the line of history of its own command (commands.history_stmts).
    if col == "epic_id":
        out.append(("insert into events(at, actor, via, subject_type, subject_id, kind, payload) select ?, ?, 'api', 'epic', ?, ?, ? where changes() > 0",
                    (now, actor, sid, "epic.question_answered" if answer else "epic.question_asked",
                     json.dumps({"about": question, "text": text, "agent": to["agent"] or to["through"]}, sort_keys=True))))
    elif command is None:
        out.append(("insert into events(at, actor, via, subject_type, subject_id, kind, payload) select ?, ?, 'api', 'task', ?, 'task.message_queued', "
                    "json_set(?, '$.message', (select max(id) from runner_messages)) where changes() > 0", (now, actor, sid, json.dumps(payload, sort_keys=True))))
    return out


# --- what became of it ---

THREAD_MAX = 20
_ROWS = ("select q.*, coalesce(m.delivered_at, s.delivered_at) as delivered_at, coalesce(m.acted_at, s.acted_at) as acted_at, "
         "coalesce(m.reply, s.reply) as reply, m.reply_by, coalesce(m.not_sent_at, s.not_sent_at) as not_sent_at, "
         "coalesce(m.not_sent_reason, case when s.not_sent_at is not null then s.reason end) as not_sent_reason, "
         "m.runner, m.held_reason from question_messages q left join runner_messages m on m.id = q.message_id left join source_messages s on s.command = q.command ")


def _lost(r: dict, now: int) -> bool:
    """It did not arrive, and never will: its carrier said so, or it waited too long for one that says so late or never."""
    return r["not_sent_at"] is not None or (r["runner"] == kinds.CARRIED and r["delivered_at"] is None and r["held_reason"] != rq.UNSURE
                                            and now - r["created_at"] > rq.NOTE_MAX_AGE)


async def thread(repo, col: str, id_: int, now: int) -> list[dict]:
    """What he wrote about the questions of a task or epic, newest first, with where each stands and the agent's reply."""
    rows = await repo.query(f"{_ROWS} where q.{col} = ? order by q.id desc limit {THREAD_MAX}", (id_,))
    return redact([{**{k: r[k] for k in ("id", "kind", "question", "reply_code", "text", "agent", "through", "created_at", "delivered_at", "acted_at", "reply", "reply_by")},
                    "state": "not_sent" if _lost(r, now) else rq.state_of(r),
                    **({"not_sent_reason": r["not_sent_reason"] or "too_old"} if _lost(r, now) else {})} for r in rows])


async def settle(repo, *, now: int) -> int:
    """Open each question again whose answer did not arrive (cron, and right after a carrier says so). A question asked since, a
    closed task and one merged away keep what they have."""
    rows = [r for r in await repo.query(f"{_ROWS} where q.kind = 'answer' and q.returned_at is null and q.created_at > ? and m.acted_at is null and s.acted_at is null",
                                        (now - rq.REPLY_WATCH,)) if _lost(r, now)]
    for r in rows:
        table, sid = ("epics", r["epic_id"]) if r["epic_id"] else ("tasks", r["task_id"])
        was = json.loads(r["was"] or "{}")
        out = [("update question_messages set returned_at = ? where id = ? and returned_at is null", (now, r["id"]))]
        if was:
            live = "manual_column != 'canceled'" if table == "epics" else "status != 'canceled' and merged_into is null"
            out += [(f"update {table} set {', '.join(f'{k} = ?' for k in was)}, updated_at = ? where id = ? and question is null and {live} and changes() > 0",
                     (*was.values(), now, sid)),
                    ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) select ?, 'cron', 'cron', ?, ?, ?, ? where changes() > 0",
                     (now, table[:-1], sid, f"{table[:-1]}.updated", json.dumps({"question": {"from": None, "to": was["question"]}}, sort_keys=True)))]
        await repo.batch(out)
        epic = r["epic_id"] or (await repo.first("select epic_id from tasks where id = ?", (sid,)))["epic_id"]
        await recompute_epics(repo, {epic} - {None}, actor="cron", via="cron", now=now)
    return len(rows)


async def send(repo, s: dict, kind: str, question: str, code: str | None, text: str, to: dict, *, base: str, who: str, actor: str, now: int, binding=None) -> str | None:
    """Queue it. None when it went, else why not: `already_answered`, or what the gateway said."""
    full = message(s, kind, question, code, text, to, base=base)
    given, more = None, []
    if to.get("source"):
        c = {"kind": "note", "from": who, "record": to["record"], "text": full}
        c["id"] = await commands.new_id(repo, to["source"], s["id"], c)
        c["task"] = await rq.brief(repo, s["id"], base)
        status, got = await commands.give(binding, to["source"], c)
        if status != 200:
            return got["error"] if status == 409 else "no_answer"
        given, more = c["id"], commands.history_stmts(s["id"], to["source"], got, now=now, actor=actor)
    done = await repo.batch([*stmts(s, kind, question, code, text, to, full=full, who=who, actor=actor, now=now, command=given), *more])
    if done and done[0] == 0:
        return "already_answered"
    await recompute_epics(repo, {s["epic_id"]} - {None}, actor=actor, via="api", now=now)
    return None
