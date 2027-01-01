"""A task the board made for a record that was filed elsewhere since (GitHub issue #96).

The board gives a new piece of work a task of its own. When the last work on such a task goes to another task, is ignored or
goes back to Unfiled, the task has nothing left to follow, so it is canceled in the same transaction, and its history says
where the work went. It stays open when it holds anything else: other work, a question, a message, a link, or a person's edit.
Filing is no edit: a task that only changed epic, or got a design note from the filing reader, is still the board's own.
"""

# Who writes to a task without a person asking for that change on it.
BOARD = ("ingest", "gateway", "auto", "cron", "move")

# True of a row of `tasks` that the board made, that is still open and that holds nothing.
EMPTY = (
    "tasks.status in ('todo', 'in_progress', 'review') and tasks.merged_into is null and tasks.origin_item_id is not null "
    "and tasks.question is null and tasks.reply_code is null "
    "and not exists (select 1 from items i where i.task_id = tasks.id) "
    "and not exists (select 1 from decisions d where d.task_id = tasks.id) "
    "and not exists (select 1 from runner_messages m where m.task_id = tasks.id) "
    "and not exists (select 1 from source_messages m where m.task_id = tasks.id) "
    "and not exists (select 1 from doc_links l where l.subject_type = 'task' and l.subject_id = tasks.id and l.added_by != 'auto-file') "
    "and not exists (select 1 from relations r where (r.from_type = 'task' and r.from_id = tasks.id) "
    "or (r.to_type = 'task' and r.to_id = tasks.id)) "
    "and not exists (select 1 from events e where e.subject_type = 'task' and e.subject_id = tasks.id "
    f"and e.kind != 'task.created' and e.via not in ({', '.join(repr(v) for v in BOARD)}) "
    "and not (e.kind = 'doc_links.replaced' and json_extract(e.payload, '$.undo') = 1) "
    "and not (e.kind = 'task.updated' and not exists (select 1 from json_each(e.payload) j where j.key not in ('epic_key', 'undo'))))")

WENT, IGNORED, UNFILED = "its only work went to ", "its only work was ignored", "its only work went back to Unfiled"


def cancel_stmts(task_id: int | None, *, item: dict, actor: str, via: str, now: int, to: str | None = None,
                 to_id: int | None = None, reason: str = WENT) -> list:
    """Cancel the task that `item` (its `source` and `external_id`) just left, when that leaves it empty. For the end of the
    batch that moves the item. `to` is the key of the task it went to, or `to_id` its id."""
    if task_id is None:
        return []
    return [
        # The event first, while the old status is there; the update follows only when it was written.
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) select ?, ?, ?, 'task', id, "
         "'task.status_changed', json_object('from', status, 'to', 'canceled', 'reason', "
         "? || coalesce(?, (select key from tasks t where t.id = ?), ''), 'item', ?) "
         f"from tasks where id = ? and {EMPTY}",
         (now, actor, via, reason, to, to_id, f"{item['source']}:{item['external_id']}", task_id)),
        ("update tasks set status = 'canceled', updated_at = ? where id = ? and changes() > 0", (now, task_id)),
    ]
