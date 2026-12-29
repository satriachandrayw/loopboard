"""A merge takes the open questions along, and an undo brings them back (loopboard#106).

Three kinds of question can be open on a task that is merged away:
- decisions linked to it (a card on its issue, a D-code about its pull request): they are linked to the survivor;
- its own question, when it was made from an ask: that ask's decision is linked to the survivor too. Its own row is gone
  with its task, so the survivor asks it (reads.TASKS_SQL, `card_ask`);
- its own question written on the task by hand: the survivor takes the question and its waiter.

Only the link moves, never the decision's target or where it was asked, so an answer reaches the agent that asked. A task
asks one question of its own, so a merge of two that each do is refused: one would hide the other.
"""
import json

from .derive import derive_task
from .model import MERGE_DEPTH, ValidationError

SEQ = "(select coalesce(max(seq), 0) + 1 from decisions)"
ASK = ("question", "answer_how", "reply_code", "ask_kind", "not_before")
# Over `decisions d`: the task made from this ask was merged away, so no task of its own asks it.
ORPHAN = "exists (select 1 from tasks o where o.reply_code = d.reply_code and o.merged_into is not null)"


async def _own_question(repo, task) -> tuple[bool, dict | None]:
    """(it asks the owner something of its own now, the decision behind that)."""
    if not task["question"] or task["status"] in ("done", "canceled"):
        return False, None
    d = task["reply_code"] and await repo.first("select id, status from decisions where reply_code = ?", (task["reply_code"],))
    return (True, None) if not d else (d["status"] == "open", d)


def _link(ids, *, frm, to, actor, via, now) -> list:
    """Link these decisions to task `to`; the event keeps where they were (`merged`), which is what an undo reads."""
    arg = json.dumps(sorted(ids))
    return [
        ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
         "select d.id, ?, ?, ?, 'decision.linked', json_object('from', json_object('task', (select key from tasks where id = d.task_id), "
         "'link_how', d.link_how), 'to', json_object('task', ?, 'link_how', d.link_how), 'merged', ?) "
         "from decisions d where d.id in (select value from json_each(?))",
         (now, actor, via, to["key"], frm, arg)),
        (f"update decisions set task_id = ?, epic_id = null, project_id = ?, updated_at = ?, seq = {SEQ} "
         "where id in (select value from json_each(?))", (to["id"], to["project_id"], now, arg)),
    ]


async def carry(repo, a, b, *, actor, via, now) -> list:
    """The statements that take the open questions of `a` to `b`, for the batch that merges them."""
    asks, own = await _own_question(repo, a)
    ids = {r["id"] for r in await repo.query("select id from decisions where task_id = ? and status = 'open'", (a["id"],))}
    if asks and own:
        ids.add(own["id"])
    if not asks and not ids:
        return []
    items = await repo.query("select * from items where task_id in (?, ?)", (a["id"], b["id"]))
    if derive_task(b, items).status in ("done", "canceled"):
        raise ValidationError(f"{a['key']} has an open question and {b['key']} is closed: answer the question first")
    if asks and (await _own_question(repo, b))[0]:
        raise ValidationError(f"{a['key']} and {b['key']} each ask a question: answer one of them first")
    out = _link(ids, frm=a["key"], to=b, actor=actor, via=via, now=now) if ids else []
    if asks and not own:
        changed = {k: {"from": b[k], "to": a[k]} for k in (*ASK, "waiting_on") if a[k] != b[k]}
        out += [
            (f"update tasks set {', '.join(f'{k} = ?' for k in (*ASK, 'waiting_on'))}, updated_at = ? where id = ?",
             (*(a[k] for k in ASK), a["waiting_on"], now, b["id"])),
            # What it waits for (loopboard#105) comes along, or it would leave Later.
            ("insert or ignore into relations(from_type, from_id, kind, to_type, to_id, created_at) "
             "select from_type, from_id, kind, to_type, ?, ? from relations where kind = 'blocks' and to_type = 'task' and to_id = ? "
             "and not (from_type = 'task' and from_id = ?)", (b["id"], now, a["id"], b["id"])),
            ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) values (?, ?, ?, 'task', ?, 'task.updated', ?)",
             (now, actor, via, b["id"], json.dumps({**changed, "asked_by": a["key"]}, sort_keys=True))),
        ]
    return out


async def bring_back(repo, a, b, *, actor, now) -> list:
    """The statements that take them back to `a`: those still where the merge put them, answered since or not."""
    out = []
    moved = await repo.query(
        "select d.id, (select t.id from tasks t where t.key = json_extract(e.payload, '$.from.task')) as back "
        "from decisions d join decision_events e on e.id = (select max(x.id) from decision_events x "
        "where x.decision_id = d.id and x.kind = 'decision.linked') "
        "where d.task_id = ? and json_extract(e.payload, '$.merged') = ?", (b["id"], a["key"]))
    for d in moved:
        out += [
            ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
             "select ?, ?, ?, 'api', 'decision.linked', json_object('from', json_object('task', ?), "
             "'to', json_object('task', (select key from tasks where id = ?)), 'undo', json('true'))",
             (d["id"], now, actor, b["key"], d["back"])),
            (f"update decisions set task_id = ?, updated_at = ?, seq = {SEQ} where id = ?", (d["back"], now, d["id"])),
        ]
    e = await repo.first("select at, payload from events where subject_type = 'task' and subject_id = ? and kind = 'task.updated' "
                         "and json_extract(payload, '$.asked_by') = ? order by id desc limit 1", (b["id"], a["key"]))
    if e and b["question"] == a["question"]:
        was = {k: v["from"] for k, v in json.loads(e["payload"]).items() if k != "asked_by"}
        old = {k: was.get(k, b[k]) for k in (*ASK, "waiting_on")}
        out += [
            (f"update tasks set {', '.join(f'{k} = ?' for k in old)}, updated_at = ? where id = ?", (*old.values(), now, b["id"])),
            ("delete from relations where kind = 'blocks' and to_type = 'task' and to_id = ? and created_at = ? and exists "
             "(select 1 from relations r where r.kind = 'blocks' and r.to_type = 'task' and r.to_id = ? "
             "and r.from_type = relations.from_type and r.from_id = relations.from_id)", (b["id"], e["at"], a["id"])),
        ]
    return out


async def settle(repo, *, now: int) -> int:
    """The cron: an open decision linked to a merged-away task, or to none while its own task was merged away, goes to the
    survivor. So do the ones merged before this rule, and one that is asked again after the merge."""
    rows = await repo.query(
        "select d.id, t.id as task_id, t.key, t.merged_into from decisions d join tasks t on t.id = d.task_id "
        "where d.status = 'open' and t.merged_into is not null "
        "union all select d.id, t.id, t.key, t.merged_into from decisions d join tasks t on t.reply_code = d.reply_code "
        "where d.status = 'open' and d.task_id is null and d.epic_id is null and t.merged_into is not null")
    out = []
    for r in {r["id"]: r for r in rows}.values():
        to = {"merged_into": r["merged_into"]}
        for _ in range(MERGE_DEPTH):
            if not to["merged_into"]:
                break
            to = await repo.first("select id, key, project_id, merged_into from tasks where id = ?", (to["merged_into"],))
        if not to["merged_into"]:
            out += _link([r["id"]], frm=r["key"], to=to, actor="cron", via="cron", now=now)
    if out:
        await repo.batch(out)
    return len(out) // 2
