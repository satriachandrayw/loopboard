"""An open task stops waiting on the owner when the only thing that said so is a closed record (loopboard#104).

A source says who its record waits on, and the task made from the record follows it (`ingest._follow_waiting_on`). A closed
record names nobody, so the owner stayed the waiter for good when his answer and the close fell between two syncs. The
answer can also come after the close, so this is a rule over what is stored, not over one change: the ingest applies it to
the records it closes, the cron to every task.

A task is put right when it waits on a person, the record it was made from is closed, another record is still open, and
nothing left on it is his: no open record names a person, no question of its own or linked decision is open, and nobody
set the waiter by hand. It then waits on whoever its open records name, a running worker first. An untriaged issue names
nobody (its waiter is who would sort it, loopboard#64), so the closed record's own agent comes before it.

Only the waiter and `updated_at` change: it is no work, so no clock moves."""
import json

from . import kinds

_CLOSED = ("({i}.status_category in ('done', 'canceled') "
           "or {i}.status_category = 'review' and {i}.merged_at is not null and {i}.live_at is not null)")
_OPEN = f"i.task_id = tasks.id and i.filing != 'ignored' and not {_CLOSED.format(i='i')}"
_UNTRIAGED = f"(i.status_category = 'backlog' and {kinds.sql_is('i', 'request')})"
# The newest event that said who the task waits on: a person's edit (or a task he made) is by hand and stands.
_BY_HAND = ("coalesce((select e.via from events e where e.subject_type = 'task' and e.subject_id = tasks.id "
            "and (e.kind = 'task.created' or json_extract(e.payload, '$.waiting_on') is not null) "
            "order by e.id desc limit 1), '') = 'api'")
# `case` keeps the order: `events` has no index, and SQLite else reads all of it for every task that waits on a person.
_STUCK = (
    "waiting_on like 'human:%' and case when status != 'canceled' and done_over_links_at is null and merged_into is null "
    f"and exists (select 1 from items o where o.id = tasks.origin_item_id and {_CLOSED.format(i='o')}) "
    f"and exists (select 1 from items i where {_OPEN}) "
    f"and not exists (select 1 from items i where {_OPEN} and i.waiting_on like 'human:%') "
    "and not (coalesce(question, '') != '' "
    "and coalesce((select d.status from decisions d where d.reply_code = tasks.reply_code), 'open') = 'open') "
    # A list, read once: `decisions` has no index on task_id.
    "and id not in (select d.task_id from decisions d where d.status = 'open' and d.optional = 0 and d.task_id is not null) "
    f"then not {_BY_HAND} else 0 end")
_NAMED = (f"select i.waiting_on from items i where {_OPEN} and coalesce(i.waiting_on, '') != '' and {{which}} "
          f"order by ({kinds.sql_is('i', *kinds.WORKING)} and i.status_category = 'in_progress') desc, i.last_activity_at desc, i.id desc limit 1")
_NOW_ON = (f"coalesce(({_NAMED.format(which=f'not {_UNTRIAGED}')}), "
           "(select o.owner from items o where o.id = tasks.origin_item_id and o.owner like 'agent:%'), "
           f"({_NAMED.format(which=_UNTRIAGED)}), 'agent:unassigned')")


def stmts(which: str, args=(), *, actor: str, via: str, now: int) -> list:
    """The event, then the update, for the tasks `which` picks. The event reads the waiter before it moves."""
    where = f"{which} and {_STUCK}"
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "select ?, ?, ?, 'task', id, 'task.updated', json_object('waiting_on', json_object('from', waiting_on, 'to', "
         f"{_NOW_ON})) from tasks where {where}", (now, actor, via, *args)),
        (f"update tasks set waiting_on = {_NOW_ON}, updated_at = ? where {where}", (now, *args)),
    ]


def closed_stmts(closed, *, source: str, actor: str, via: str, now: int) -> list:
    """For the tasks made from these records of `source`, which this request closed."""
    return stmts("origin_item_id in (select r.id from json_each(?) j cross join items r on r.source = ? and r.external_id = j.value)",
                 (json.dumps(sorted(closed)), source), actor=actor, via=via, now=now)


async def settle(repo, *, now: int) -> int:
    """The cron's pass over every task. It reads first, so the by-hand test, a read of `events`, runs once a pass
    and only for a task everything else holds for."""
    ids = [r["id"] for r in await repo.query(f"select id from tasks where {_STUCK}")]
    if ids:
        await repo.batch(stmts("id in (select value from json_each(?))", (json.dumps(ids),), actor="cron", via="cron", now=now))
    return len(ids)
