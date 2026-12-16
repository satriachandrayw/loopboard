-- A scheduled wait (GitHub issue #7): an item that waits on its source says when its next check is and what
-- wakes it, sent by the Orca and Kanban connectors behind `send_wait`. `wait_known` is 1 once the source said
-- (a wait with nothing booked is known and empty); `wait_until` is the next wake in epoch seconds, `wait_event`
-- the event that can wake it sooner ("checks of #459"). The task's label and its stalled flag read them.
-- Expand-only: three nullable columns that code without them never reads or writes.
alter table items add column wait_known integer check (wait_known is null or wait_known = 1);
alter table items add column wait_until integer;
alter table items add column wait_event text;
