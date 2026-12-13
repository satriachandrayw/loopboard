-- One-off: close the open tasks made from Hermes asks (source 'hermes-asks') whose decision already
-- closed, as the Worker now does when a decision closes (worker/src/loopboard/ask_tasks.py). Answered
-- (or on to picked up, done, failed) -> done, confirmed when answered; moot, expired, dropped ->
-- canceled. Data only, no schema change: the code that is live keeps working with it. Tasks of other
-- sources, tasks asked by hand, merged tasks and tasks already closed are left alone. One
-- task.status_changed event per task, with the decision and its outcome as the reason.

insert into events(at, actor, via, subject_type, subject_id, kind, payload)
select cast(strftime('%s', 'now') as integer), 'migration', 'migration', 'task', t.id, 'task.status_changed',
       json_object('from', t.status,
                   'to', case when d.status in ('moot', 'expired', 'dropped') then 'canceled' else 'done' end,
                   'reason', 'Decision ' || d.reply_code || ' ' || d.status, 'decision', d.reply_code)
from tasks t
join decisions d on d.reply_code = t.reply_code
join items i on i.id = t.origin_item_id and i.source = d.source and i.external_id = d.external_id
where d.source = 'hermes-asks' and d.status != 'open' and t.merged_into is null
  and t.status in ('todo', 'in_progress', 'review')
order by t.id;

update tasks set
  status = (select case when d.status in ('moot', 'expired', 'dropped') then 'canceled' else 'done' end
            from decisions d where d.reply_code = tasks.reply_code),
  done_confirmed_at = (select case when d.status in ('moot', 'expired', 'dropped') then null else d.status_at end
                       from decisions d where d.reply_code = tasks.reply_code),
  last_activity_at = max(last_activity_at, (select d.status_at from decisions d where d.reply_code = tasks.reply_code)),
  updated_at = cast(strftime('%s', 'now') as integer)
where id in (
  select t.id from tasks t
  join decisions d on d.reply_code = t.reply_code
  join items i on i.id = t.origin_item_id and i.source = d.source and i.external_id = d.external_id
  where d.source = 'hermes-asks' and d.status != 'open' and t.merged_into is null
    and t.status in ('todo', 'in_progress', 'review'));
