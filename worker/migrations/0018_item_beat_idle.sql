-- The heartbeat's idle run (GitHub issue #26): `beat_idle` is 1 when the item's agent run has ended its turn and
-- sits idle at its prompt, waiting for input (an Orca worker with `activity: idle`, sent by the Orca connector
-- behind `send_beat`). Such a run reads Not working with its last beat, never Quiet. Null means not idle.
-- Expand-only: one nullable column that code without it never reads or writes.
alter table items add column beat_idle integer check (beat_idle is null or beat_idle = 1);
