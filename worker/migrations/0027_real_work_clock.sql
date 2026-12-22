-- The stalled clock of tasks and epics, `last_activity_at`, now moves only on real work (loopboard#64). Until this
-- release every board edit moved it (filing, text, type, epic), so an old issue filed or reworded yesterday read as
-- fresh. This sets each open task's and epic's clock back to its newest real event: a status change, a confirm, a
-- question asked, an answer, a note to the agent and its reply, or its epic leaving Backlog (which restarts its tasks'
-- clock); with none, to when it was made. It only ever moves a clock back.
-- Expand-only: no column or index changes, and code that does not know the rule keeps working. One pass over events.

with work(task_id, at) as materialized (
  select task_id, max(at) from (
    select subject_id as task_id, at from events
     where subject_type = 'task' and via != 'migration'
       and (kind in ('task.status_changed', 'task.done_confirmed', 'task.message_queued', 'task.message_acted')
            or (kind = 'task.updated' and json_extract(payload, '$.question') is not null))
    union all
    select task_id, answered_at from decisions where task_id is not null and answered_at is not null
    union all
    select t.id, e.at from events e join tasks t on t.epic_id = e.subject_id
     where e.subject_type = 'epic' and e.kind = 'epic.updated'
       and json_extract(e.payload, '$.manual_column') = 'todo' and t.created_at <= e.at
  ) group by task_id
)
update tasks set last_activity_at =
  min(last_activity_at, max(created_at, coalesce((select w.at from work w where w.task_id = tasks.id), 0)))
where status in ('todo', 'in_progress', 'review');

with work(epic_id, at) as materialized (
  select epic_id, max(at) from (
    select subject_id as epic_id, at from events
     where subject_type = 'epic'
       and (kind = 'epic.confirmed_done'
            or (kind = 'epic.updated' and (json_extract(payload, '$.manual_column') is not null
                                           or json_extract(payload, '$.question') is not null)))
    union all
    select t.epic_id, e.at from events e join tasks t on t.id = e.subject_id
     where e.subject_type = 'task' and e.kind in ('task.status_changed', 'task.done_confirmed') and e.via != 'migration'
       and t.epic_id is not null
    union all
    select epic_id, last_activity_at from items where epic_id is not null
  ) group by epic_id
)
update epics set last_activity_at =
  min(last_activity_at, max(created_at, coalesce((select w.at from work w where w.epic_id = epics.id), 0)));
