-- The heartbeat (docs/design-task-page-f.md § The heartbeat marker, GitHub issues #7 and #9): an agent run's last
-- sign of life, sent by the Kanban and Orca connectors behind their `send_beat` switch. `beat_at` is the run's
-- newest beat (epoch seconds) and `beat_note` the short note it carried. The task page reads them into one marker:
-- Working, Quiet or Not working.
-- Expand-only: two nullable columns that code without them never reads or writes.
alter table items add column beat_at integer;
alter table items add column beat_note text check (beat_note is null or length(beat_note) <= 120);
