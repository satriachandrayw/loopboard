"""The task made from an ask (its mirror task) follows its decision (docs/api.md, Decisions).

When a decision's status changes, its mirror task moves with it: answered (and on to picked up, done or
failed) closes it `done`, confirmed; moot, expired or dropped cancel it; a reopened decision reopens it to
`todo`. Each move writes one `task.status_changed` event whose `reason` names the decision and its outcome.

The mirror task is the task whose origin item is the decision's own ask item (same source and external
id) and that carries the decision's reply code; a task asked by hand with the same code is not one. Only an
open task closes and only a closed one reopens, so a task closed by hand stays closed, and the statements
are a no-op when there is nothing to move. They read the decision's stored status, so they go after the
statement that changes it, in the same batch.
"""
from .decisions import REOPENABLE

DONE = ("answered", "picked_up", "done", "failed")
OPEN_TASK = ("todo", "in_progress", "review")

MIRROR = ("t.reply_code = d.reply_code and t.merged_into is null and t.origin_item_id = "
          "(select i.id from items i where i.source = d.source and i.external_id = d.external_id)")
_IN = lambda vals: ", ".join(f"'{v}'" for v in vals)  # noqa: E731  (constants only, never input)
TO = (f"case when d.status in ({_IN(DONE)}) then 'done' when d.status in ({_IN(REOPENABLE)}) then 'canceled' "
      "when d.status = 'open' then 'todo' end")
MOVES = (f"((d.status != 'open' and t.status in ({_IN(OPEN_TASK)})) "
         "or (d.status = 'open' and t.status in ('done', 'canceled')))")
REASON = "'Decision ' || d.reply_code || ' ' || case when d.status = 'open' then 'reopened' else d.status end"
MOVING = f"select t.id from decisions d join tasks t on {MIRROR} where d.reply_code = ? and {MOVES}"

# The epic of a decision's mirror task, for a select over `decisions d` (the ingest loads it with the decision).
MIRROR_EPIC = f"(select t.epic_id from tasks t where {MIRROR}) as mirror_epic_id"


def task_stmts(code: str, *, actor: str, via: str, now: int) -> list:
    """Event, then update: the event reads the task's status before it moves."""
    to = f"(select {TO} from decisions d where d.reply_code = ?)"
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         f"select ?, ?, ?, 'task', t.id, 'task.status_changed', json_object('from', t.status, 'to', {TO}, "
         f"'reason', {REASON}, 'decision', d.reply_code) from decisions d join tasks t on {MIRROR} "
         f"where d.reply_code = ? and {MOVES}",
         (now, actor, via, code)),
        (f"update tasks set status = {to}, done_confirmed_at = case when {to} = 'done' then ? end, "
         f"last_activity_at = ?, updated_at = ? where id in ({MOVING})",
         (code, code, now, now, now, code)),
    ]
