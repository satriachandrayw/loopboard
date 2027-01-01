"""The runner queue (docs/design-runner-queue.md): one outbound queue per runner.

The owner's answers, send-backs, revision requests and cancels wait in `runner_messages` for the runner that owns
the task (Hermes or Orca). The runner pulls them, acts on its own record (reopens its Kanban card or Orca item),
and acknowledges twice: delivered, then acted on. Loopboard never reaches into a runner and never writes into a
runner's own system: a send-back only queues a message.

Who owns a task comes from its links. The task's origin item decides first, then its other links:
- a Kanban card, or a Hermes ask (`hermes-asks`) -> the Hermes runner;
- an Orca item or one of its workers -> the Orca runner, addressed by the item;
- a Paperclip issue -> nobody: Paperclip is tracked only, and is answered at its source. The one exception is a note
  (`comment`): in the projects PAPERCLIP_NOTES names, it waits in a third queue, `paperclip`, for our own delivery
  script, which posts it as one comment on the issue (loopboard#72). Only a click by the owner queues one; the
  agent's reply is stored on the message and shown, never queued. His answer to a question card on such an issue
  (`answer` with `card_answer`, loopboard#73) waits in the same queue, behind its own switch (card_answers.py), and so does
  his Ask to validate (loopboard#111), wherever a note may go: one at a time, as each starts the agent.

The owner may also ask the owning agent to validate a task (`validate`): check each done-when outcome and the one check at the end, and reply.
The runner acks it acted with the agent's reply, which the task page shows. A task no runner owns but with an open
PR waiting on the owner sends its validation to the review's runner (Hermes for a Paperclip PR).

A task waiting on the owner with an open PR also gets review actions (merge, send back, close), with or without a
decision. A review goes to the runner whose open record (card, item) owns the work; a PR no open runner record owns
(a Paperclip agent's PR, or one with no runner link) goes to Hermes, which acts on the PR itself and relays to
Paperclip. Merging stays the owner's act and is only queued: Loopboard never merges.
"""
import json

from . import kinds
from .kinds import CARRIED, RUNNERS

QUEUES = (*RUNNERS, CARRIED)  # every queue a token can pull; CARRIED has a delivery script, not an agent host
KINDS = ("answer", "send_back", "revise", "cancel", "merge", "close", "validate", "comment")
# what the owner queues from a task; `comment` is the nudge (a short note to the agent), behind NUDGE_ENABLED
OWNER_KINDS = ("send_back", "revise", "cancel", "merge", "close", "validate", "comment")
REVIEW_KINDS = ("send_back", "merge", "close")  # on a task with a review: about its PR
CLOSED = ("done", "canceled")
NEEDS_TEXT = ("send_back", "revise", "comment")  # say what to change; a cancel may go without words
SWITCHED = ("comment",)  # refused (409 nudge_off) until the Worker var NUDGE_ENABLED is "true"
TEXT_MAX = 500
EVIDENCE_MAX = 300
REPLY_MAX = 4000  # the agent's reply (a validation: one line per done-when outcome and check), sent with its acted ack
PULL_MAX = 50
ACT_STATES = ("delivered", "acted")
# Notes to Paperclip. A note older than this is never sent: an old note would surprise the agent.
NOTE_MAX_AGE = 24 * 3600
REPLY_WATCH = 14 * 86400  # how long a sent note is still watched for the agent's reply
# Why a note still waits, and why it was not sent; web/src/paperNote.ts words both (a test keeps the lists equal).
UNSURE = "unsure"  # Paperclip did not confirm the post: it may be there already, so its age alone does not end it
HELD = ("paperclip_down", "login_refused", UNSURE, "agent_retry")
HELD_ANSWER = ("agent_busy",)  # an answer only: Paperclip takes no answer while the asking run still saves its work
NOT_SENT = ("agent_paused", "agent_off", "issue_paused", "issue_done", "issue_canceled", "not_on_board",
            "review_format", "too_old", "refused", "issue_blocked", "card_waits", "no_agent", "switched_off")
VALIDATE_WATCH = 24 * 3600  # how long a sent Ask to validate keeps a second one from going; then he may ask again
NOT_SENT_ANSWER = ("card_answered", "card_gone", "card_changed")  # an answer only: what became of the card since he saw it
# The bump box (issue #30): a task with no runner record is nudged as itself, `task:<KEY>`, through Hermes.
TASK_TARGET = "task:"
DESCRIPTION_MAX = 1500  # the task's description in a `task:` message's view, cut


REVIEW_ROUTE = ("runner", "target", "source", "record", "declared")


def scope(runner: str) -> str:
    return f"runner:{runner}"


def _declared(i: dict) -> dict:
    """The commands a gateway source said it accepts: the page shows those and no others. Absent for the sources that do not use
    the gateway."""
    return {"declared": json.loads(i.get("declared") or "[]")} if i.get("record_kind") else {}


def _takes(i: dict, *which: str) -> bool:
    """Whether its source said it takes one of these commands (the contract's words), so the gateway carries them to it."""
    return bool(set(which or [commands_word(k) for k in OWNER_KINDS]) & set(_declared(i).get("declared", ())))


def commands_word(kind: str) -> str:
    """The contract's word for one of the board's kinds of message."""
    return "note" if kind == "comment" else kind


def _by_gateway(i: dict) -> dict:
    """Where a command about this record goes: to its source, with the record's own id. One session of an agent has none of its
    own: what is said to it is said to the work it is for (`work_record`, task_links)."""
    record = i.get("work_record") or i.get("record") or i["external_id"]
    return {"runner": i["source"], "target": f"{i['source']}:{record}", "tracked_only": False, "source_url": i.get("url"), "source": i["source"],
            "record": record, **_declared(i)}


def owner_of(items: list[dict], origin_item_id) -> dict:
    """{runner, target, tracked_only, source_url} (and `source`, whose work it is, when tracked only or on the gateway) for a task's links (rows with id, source, external_id, url,
    status_category, last_activity_at). The origin item decides first; else the newest open runner link, else the
    newest runner link; an origin the board only follows, or only such links, make the task tracked only."""
    none = {"runner": None, "target": None, "tracked_only": False, "source_url": None}
    origin = next((i for i in items if i["id"] == origin_item_id), None)
    if origin is not None and kinds.is_(origin, *kinds.WORKING) and _takes(origin):
        return _by_gateway(origin)
    if origin is not None and kinds.tracked(origin):
        return {**none, "tracked_only": True, "source_url": origin.get("url"), "source": origin["source"], **_declared(origin)}
    if origin is not None and kinds.queue(origin):
        return {**none, "runner": kinds.queue(origin), "target": kinds.queue_target(origin)}
    ranked = sorted((i for i in items if kinds.queue(i) or kinds.is_(i, *kinds.WORKING) and _takes(i)),
                    key=lambda i: (i["status_category"] not in ("done", "canceled"), i["last_activity_at"], i["id"]),
                    reverse=True)
    if ranked:
        i = ranked[0]
        if not kinds.queue(i):
            return _by_gateway(i)
        return {**none, "runner": kinds.queue(i), "target": kinds.queue_target(i)}
    paper = [i for i in items if kinds.tracked(i)]
    if paper:
        return {**none, "tracked_only": True, "source_url": paper[0].get("url"), "source": paper[0]["source"], **_declared(paper[0])}
    # No work behind the task: a question or a change of a gateway source says what may be sent about it.
    said = [i for i in items if kinds.is_(i, "question", "change") and _declared(i).get("declared")]
    if said:
        i = max(said, key=lambda i: (i["id"] == origin_item_id, i["last_activity_at"], i["id"]))
        if _takes(i):
            return _by_gateway(i)
        return {**none, "source_url": i.get("url"), "source": i["source"], **_declared(i)}
    return none


def note_of(items: list[dict], owner: dict, origin_item_id) -> dict | None:
    """Where a note on a task tracked only goes: its record at the source (an open one first, then the origin, then the
    newest), as {runner, target, ref, url, agent, closed}. `agent` is the agent the issue is assigned to (null: a note
    starts nobody), `closed` is `issue_done` or `issue_canceled` when no issue is open, since a comment would reopen
    it. None when its source takes no notes. An approval request is no issue."""
    if not owner["tracked_only"]:
        return None
    issues = [i for i in items if kinds.takes_notes(i)]
    if not issues:
        return None
    i = max(issues, key=lambda i: (i["status_category"] not in CLOSED, i["id"] == origin_item_id,
                                   i["last_activity_at"], i["id"]))
    closed = {"done": "issue_done", "canceled": "issue_canceled"}.get(i["status_category"])
    who = str(i.get("owner") or "")
    return {"runner": kinds.of(i).queue, "target": f"{i['source']}:{i['external_id']}", "ref": i["external_id"],
            "url": i.get("url"), "agent": who.removeprefix("agent:") if who.startswith("agent:") else None,
            "closed": closed}


def in_review(i: dict) -> bool:
    """An open PR waiting on the owner's review: the PR item itself waits on a human and is in review (not a draft,
    not merged or closed). The same rule tags a PR "Your review" on the task page; a PR whose checks run waits on
    `source:CI`, and one whose checks failed waits on its agent. One on hold waits on nobody."""
    from .derive import on_hold
    return ((kinds.reviewed_here(i) or kinds.is_(i, "change") and _takes(i, "merge")) and not on_hold(i) and not i.get("merged_at") and i["status_category"] == "review"
            and str(i.get("waiting_on") or "").startswith("human:"))


def review_of(items: list[dict], task: dict) -> dict | None:
    """{pr, url, runner, target, relay} when the task waits on a human and has an open PR waiting on his review
    (`in_review`); else None, so no Merge while every open PR is in checks or back with its agent. Among several
    such PRs: the task's origin first, then the newest activity. The runner is the one whose open record owns the
    work (origin first), else Hermes acting on the PR itself, relaying to the task's Paperclip issue when it has one."""
    if not str(task.get("waiting_on") or "").startswith("human:"):
        return None
    prs = [i for i in items if in_review(i)]
    if not prs:
        return None
    p = max(prs, key=lambda i: (i["id"] == task.get("origin_item_id"), i["last_activity_at"], i["id"]))
    ref = f"{p['source']}:{p['external_id']}"
    open_runs = sorted((i for i in items if (kinds.queue(i) and not kinds.is_(i, "question") or kinds.is_(i, *kinds.WORKING) and _takes(i, "merge"))
                        and i["status_category"] not in CLOSED),
                       key=lambda i: (i["id"] == task.get("origin_item_id"), i["last_activity_at"], i["id"]),
                       reverse=True)
    if open_runs:
        r = open_runs[0]
        if not kinds.queue(r):
            return {"pr": ref, "url": p.get("url"), **{k: v for k, v in _by_gateway(r).items() if k in REVIEW_ROUTE}, "relay": None}
        return {"pr": ref, "url": p.get("url"), "runner": kinds.queue(r), "target": kinds.queue_target(r), "relay": None}
    if _takes(p, "merge"):  # the change's own source merges it
        return {"pr": ref, "url": p.get("url"), **{k: v for k, v in _by_gateway(p).items() if k in REVIEW_ROUTE}, "relay": None}
    paper = next((i for i in items if kinds.tracked(i) and kinds.of(i).queue), None)
    return {"pr": ref, "url": p.get("url"), "runner": kinds.FALLBACK, "target": ref,
            "relay": f"{paper['source']}:{paper['external_id']}" if paper else None}


def waiting_agent(task: dict) -> str | None:
    """The agent name the task waits on (`agent:<name>`), else None."""
    w = str(task.get("waiting_on") or "")
    if not w.startswith("agent:"):
        return None
    return w.removeprefix("agent:").strip() or None


def awaits_confirm(task: dict, links: list[dict]) -> bool:
    """An agent marked the task done and it waits for the owner's Confirm done (derive's `awaiting_confirmation`):
    stored done, not confirmed, no live link deciding. Its stored status is closed, but its work may not be finished,
    so a note still reaches its agent (GitHub issue #36). `task` needs the columns derive reads (`status`,
    `done_confirmed_at`, `done_over_links_at`, `origin_item_id`), `links` their `filing` and `status_category`."""
    from .derive import derive_task
    return task.get("merged_into") is None and "awaiting_confirmation" in derive_task(task, links).flags


def bump_of(task: dict, agents: dict[str, str] | None, *, awaiting: bool = False) -> dict | None:
    """Who a nudge reaches on an open task no runner record owns, from the agent it waits on and the private
    BUMP_AGENTS map: a name mapped to a runner -> Hermes, with the task itself as target (Orca can only reach an
    existing item, so it has no path here); one mapped to `paperclip` or missing from the map -> nobody, and why.
    None while switched off, or for a task that waits on no agent, is closed or was merged away. `awaiting`: a task
    stored done that waits for the owner's confirm (awaits_confirm) counts as open; one that names no agent gets no
    runner, `no_runner` `no_agent`, so the page shows the box disabled with why (issue #36, R2 a)."""
    name = waiting_agent(task)
    closed = task.get("status") in CLOSED and not awaiting
    if agents is None or task.get("merged_into") is not None or closed:
        return None
    if name is None:
        return {"runner": None, "target": None, "no_runner": "no_agent", "agent": None} if awaiting else None
    runner = agents.get(name.lower())
    if runner in RUNNERS:
        return {"runner": kinds.FALLBACK, "target": f"{TASK_TARGET}{task['key']}", "unlinked": True, "agent": name}
    return {"runner": None, "target": None, "no_runner": CARRIED if runner == CARRIED else "unknown",
            "agent": name}


def source_status(items: list[dict]) -> dict | None:
    """Where a task no runner reaches stands at its source, from the record the board already holds (never a new
    call out): its work the board only follows, else its change or request (the origin first, then the newest). `synced_at` is
    when the sync last brought a change of it."""
    for which in (kinds.tracked, lambda i: kinds.is_(i, "change"), lambda i: kinds.is_(i, "request")):
        rows = [i for i in items if which(i)]
        if rows:
            i = max(rows, key=lambda i: (i.get("is_origin", False), i["last_activity_at"], i["id"]))
            return {"source": i["source"], "ref": i["external_id"], "url": i.get("url"),
                    "status": i.get("raw_status") or i["status_category"], "category": i["status_category"],
                    "synced_at": i.get("updated_at")}
    return None


def bump_read(task: dict, links: list[dict], owner: dict, agents: dict[str, str] | None, *,
              awaiting: bool = False) -> tuple[dict, dict]:
    """(owner, extra keys) of a task's messages read while the bump is on; switched off, the owner unchanged and no
    extra keys, so the read is the one before the bump. `awaiting`: see bump_of (the caller passes it only while the
    nudge is on too, issue #36)."""
    if agents is None:
        return owner, {}
    marked = [{**i, "is_origin": i["id"] == task.get("origin_item_id")} for i in links]
    if owner["tracked_only"]:
        return owner, {"agent": waiting_agent(task), "source_status": source_status(marked)}
    b = bump_of(task, agents, awaiting=awaiting) if owner["runner"] is None else None
    if b is None:
        return owner, {}
    if b["runner"]:
        return {**owner, "runner": b["runner"], "target": b["target"]}, {"unlinked": True, "agent": b["agent"]}
    status = source_status(marked)
    return ({**owner, "source_url": status["url"] if status else None},
            {"no_runner": b["no_runner"], "agent": b["agent"], "source_status": status})


async def task_links(repo, task: dict) -> list[dict]:
    return await repo.query("select id, source, external_id, record, record_kind, url, status_category, last_activity_at, merged_at, "
                            "waiting_on, raw_status, updated_at, filing, live_at, owner, labels, case when record_kind is not null then "
                            "(select commands from source_commands c where c.source = items.source) end as declared, "
                            "case when record_kind = 'run' then (select coalesce(w.record, w.external_id) from record_addresses a join record_links l "
                            "on l.address = a.address and l.source = a.source and l.type = 'worked_by' join items w on w.source = l.source and w.external_id = l.record "
                            "where a.source = items.source and a.record = items.external_id order by l.id limit 1) end as work_record "
                            "from items where task_id = ? or id = ?", (task["id"], task["origin_item_id"]))


async def task_owner(repo, task: dict) -> dict:
    return owner_of(await task_links(repo, task), task["origin_item_id"])


def state_of(row: dict) -> str:
    return "acted" if row["acted_at"] is not None else "delivered" if row["delivered_at"] is not None else "queued"


VIEW_SQL = ("select m.*, t.key as task_key, t.summary as task_summary, t.done_when as task_done_when, "
            "t.goal as task_goal, t.description as task_text, "
            "(select p.key from projects p where p.id = t.project_id) as task_project, d.reply_code as decision_code, "
            "q.kind as about_kind, q.question as about_question, q.text as about_text, "
            "e.key as epic_key, e.title as epic_title, e.goal as epic_goal "
            "from runner_messages m left join tasks t on t.id = m.task_id "
            "left join decisions d on d.id = m.decision_id "
            "left join question_messages q on q.message_id = m.id left join epics e on e.id = q.epic_id ")
VIEW_KEYS = ("id", "runner", "kind", "target", "pr", "pr_url", "relay", "task_key", "task_summary", "decision_code", "text", "created_by",
             "created_at", "delivered_at", "delivered_evidence", "acted_at", "acted_evidence", "reply")


def cut(text: str | None, n: int) -> str | None:
    return text if text is None or len(text) <= n else text[:n - 1] + "…"


def note_state(row: dict, now: int | None) -> dict:
    """What became of a note to Paperclip. One that waited over NOTE_MAX_AGE reads as not sent even when nothing
    reports it (the delivery script may be what is down); one that may be there already (`unsure`) keeps waiting."""
    reason, at = row["not_sent_reason"], row["not_sent_at"]
    state = state_of(row)
    if state == "queued" and at is None and now is not None and row["held_reason"] != UNSURE \
            and now - row["created_at"] > NOTE_MAX_AGE:
        reason, at = "too_old", row["created_at"] + NOTE_MAX_AGE
    if state == "queued" and at is not None:
        state = "not_sent"
    waits = state == "queued"
    return {"link": row["link"], "source_ref": row["source_ref"], "reply_by": row["reply_by"],
            "held_reason": row["held_reason"] if waits else None, "held_at": row["held_at"] if waits else None,
            "not_sent_reason": reason if state == "not_sent" else None,
            "not_sent_at": at if state == "not_sent" else None, "state": state}


def view(row: dict, *, base: str = "", notes: dict | None = None, now: int | None = None) -> dict:
    from .reads import acceptance_criteria, end_check
    out = {k: row[k] for k in VIEW_KEYS}
    # what a validation checks: the done when outcomes, then the one check at the end
    check = end_check(row["task_done_when"])
    out["task_criteria"] = acceptance_criteria(row["task_done_when"]) + ([f"Check: {check}"] if check else [])
    if str(row["target"] or "").startswith(TASK_TARGET) and row["task_key"]:
        # A task with no runner record (the bump box): the runner gets the brief here, as it has no read token.
        # Only these rows carry the keys, so every other message reads as before.
        out["task_goal"] = row["task_goal"]
        out["task_description"] = cut(row["task_text"], DESCRIPTION_MAX)
        out["task_url"] = f"{base.rstrip('/')}/#/task/{row['task_key']}"
        out["task_notes"] = (notes or {}).get(row["task_id"], [])  # doc-link refs only, never the notes' text
    if row.get("epic_key"):
        # About an epic itself (loopboard#130): the same keys, with the epic in the task's place, so a runner needs to know nothing new.
        out |= {"task_key": row["epic_key"], "task_summary": row["epic_title"], "task_goal": row["epic_goal"], "task_description": None,
                "task_url": f"{base.rstrip('/')}/#/epic/{row['epic_key']}", "task_notes": []}
    if row.get("about_kind"):  # his answer to a question in words, or what he wrote about it: `text` says it all in one piece
        out["about"] = {"kind": row["about_kind"], "question": row["about_question"], "text": row["about_text"]}
    out["state"] = state_of(row)
    if row["runner"] == CARRIED:  # only these rows carry the keys, so every other message reads as before
        out.update(note_state(row, now))
        out["project"] = row["task_project"]  # with the issue's prefix it names the one company the message may go to
        if row.get("card_answer"):
            out["card_answer"] = json.loads(row["card_answer"])
    return out


async def task_notes(repo, task_ids: list[int]) -> dict[int, list[dict]]:
    if not task_ids:
        return {}
    rows = await repo.query("select subject_id, kind, ref, title, role from doc_links where subject_type = 'task' "
                            f"and subject_id in ({', '.join('?' * len(task_ids))}) order by id", tuple(task_ids))
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(r["subject_id"], []).append({k: r[k] for k in ("kind", "ref", "title", "role")})
    return out


async def views(repo, where: str, args=(), *, order="m.id", limit=None, base: str = "",
                now: int | None = None) -> list[dict]:
    sql = f"{VIEW_SQL}where {where} order by {order}" + (f" limit {int(limit)}" if limit else "")
    rows = await repo.query(sql, args)
    bumps = sorted({r["task_id"] for r in rows if str(r["target"] or "").startswith(TASK_TARGET) and r["task_id"]})
    notes = await task_notes(repo, bumps)  # no read at all unless a `task:` message is among them
    return [view(r, base=base, notes=notes, now=now) for r in rows]


async def brief(repo, task_id: int, base: str) -> dict:
    """The task as a source on the gateway gets it with a command (docs/contract.md, task)."""
    from .reads import acceptance_criteria, end_check
    t = await repo.first("select key, summary, goal, description, done_when from tasks where id = ?", (task_id,))
    check = end_check(t["done_when"])
    notes = (await task_notes(repo, [task_id])).get(task_id, [])
    out = {"key": t["key"], "summary": t["summary"], "goal": t["goal"], "description": cut(t["description"], DESCRIPTION_MAX),
           "done_when": acceptance_criteria(t["done_when"]) + ([f"Check: {check}"] if check else []), "url": f"{base.rstrip('/')}/#/task/{t['key']}",
           "notes": [{"title": n["title"], "ref": n["ref"]} for n in notes]}
    return {k: v for k, v in out.items() if v}


def validate_waits(col: str, now: int) -> tuple[str, tuple]:
    """Whether an Ask to validate on the target `col` still waits: queued (not too old to go), or sent and not answered for
    VALIDATE_WATCH. As SQL, so the check and the insert are one statement."""
    return (f"exists (select 1 from runner_messages w where w.runner = ? and w.kind = 'validate' and w.target = {col} and w.acted_at is null "
            "and w.not_sent_at is null and (case when w.delivered_at is null then w.created_at > ? or w.held_reason = ? else w.delivered_at > ? end))",
            (CARRIED, now - NOTE_MAX_AGE, UNSURE, now - VALIDATE_WATCH))


def event_stmt(task_id, kind: str, payload: dict, *, actor: str, via: str, now: int, guard: bool = False):
    """One task event; with `guard`, only when the statement before it changed a row."""
    return ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
            f"select ?, ?, ?, 'task', ?, ?, ? {'where changes() > 0' if guard else ''}",
            (now, actor, via, task_id, kind, json.dumps(payload, sort_keys=True)))


def moved_stmt(task_id, now: int, *, guard: bool = False):
    """The task moved (loopboard#64): the owner's note, or the agent acting on one."""
    return (f"update tasks set last_activity_at = ? where id = ?{' and changes() > 0' if guard else ''}", (now, task_id))


async def on_board(repo, msgs: list[dict]) -> list[dict]:
    """Each pulled note with `on_board`: its issue is still an item of the task it was written on. The delivery script
    refuses one that is not, so nothing reaches an issue the board stopped showing."""
    rows = await repo.query("select m.id from runner_messages m join items i on i.source = ? "
                            "and i.external_id = substr(m.target, ?) and i.task_id = m.task_id and i.filing != 'ignored' "
                            "where m.id in (select value from json_each(?))",
                            (CARRIED, len(CARRIED) + 2, json.dumps([m["id"] for m in msgs]))) if msgs else []
    there = {r["id"] for r in rows}
    return [{**m, "on_board": m["id"] in there} for m in msgs]


REOPEN_REASON = "a note says what is missing"


def reopen_stmts(task: dict, mid: int, *, actor: str, now: int) -> list:
    """A note on a task waiting for the owner's Confirm done (issue #36) moves it back to in progress, waiting on its
    agent; only while it still waits (stored done, unconfirmed), and the status row only when that changed a row.
    The agent's next done brings the confirm back (writes.set_task_status). The note's id goes in `note`, never
    `message`: the activity read draws any event with a `message` as that message's row (a second nudge row)."""
    return [("update tasks set status = 'in_progress', last_activity_at = ?, updated_at = ? "
             "where id = ? and status = 'done' and done_confirmed_at is null and merged_into is null",
             (now, now, task["id"])),
            event_stmt(task["id"], "task.status_changed",
                       {"from": "done", "to": "in_progress", "reason": REOPEN_REASON, "note": mid},
                       actor=actor, via="api", now=now, guard=True),
            ("update epics set last_activity_at = ?, updated_at = ? where id = ?", (now, now, task.get("epic_id")))]


def answer_stmt(decision_id: int, *, who: str, now: int):
    """Queue a Loopboard answer for the Hermes runner (goes right after the statement that records the answer,
    and only when that changed a row). The answer is read back from the stored decision."""
    return ("insert into runner_messages(runner, kind, task_id, decision_id, target, text, created_by, created_at) "
            f"select '{kinds.FALLBACK}', 'answer', d.task_id, d.id, '{kinds.ASK_TARGET}' || d.reply_code, d.answer, ?, ? "
            "from decisions d where d.id = ? and d.source = ? and changes() > 0",
            (who, now, decision_id, kinds.ANSWERS))


def decision_report_stmt(decision_id: int, kind: str, evidence: str | None, now: int):
    """A delivery event of a decision moves its queued answer: delivered (or too late) -> delivered; picked up,
    done or failed -> acted on. None when the kind moves nothing."""
    if kind in ("decision.delivered", "decision.too_late"):
        note = evidence or kind.removeprefix("decision.")
        if kind == "decision.too_late":
            note = f"too late: {evidence}" if evidence else "too late"
        return ("update runner_messages set delivered_at = ?, delivered_evidence = ? "
                "where decision_id = ? and kind = 'answer' and delivered_at is null",
                (now, note[:EVIDENCE_MAX], decision_id))
    if kind in ("decision.picked_up", "decision.done", "decision.failed"):
        note = (evidence or kind.removeprefix("decision.").replace("_", " "))[:EVIDENCE_MAX]
        return ("update runner_messages set acted_at = ?, acted_evidence = ?, delivered_at = coalesce(delivered_at, ?) "
                "where decision_id = ? and kind = 'answer' and acted_at is null",
                (now, note, now, decision_id))
    return None
