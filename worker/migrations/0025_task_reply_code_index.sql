-- Find a decision's own question task by its reply code through an index (GitHub issue #56, LOOPBOARD-204).
-- The task lists' follow-ups read (`reads.FOLLOW_UPS_SQL`: a merge's later questions and each one's `ask_task`) looks
-- the task up by `reply_code` alone, so it read every task once per follow-up on every board, epic and task-list load.
-- An ask's mirror lookups also name the origin item; SQLite keeps `tasks_origin_item_id` (0023) for those.
-- Partial on `is not null`: an `=` lookup implies it, and tasks that ask nothing stay out of the index.
-- Expand-only: an index changes no row, and code that does not know it runs as before, only slower.

create index tasks_reply_code on tasks(reply_code) where reply_code is not null;
