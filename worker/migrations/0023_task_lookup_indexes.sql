-- Find a task by its origin item through an index (GitHub issue #56). An ask's mirror task (`ask_tasks.MIRROR`: same
-- reply code, origin = the decision's own item) and the task a source's text or waiter follows (`origin_item_id = ...`)
-- were found by reading every task, once per decision or item on every sync.
-- One index serves both: every lookup by reply code also names the origin item, which picks one task, so an index on
-- `reply_code` would go unused (SQLite's plan takes this one when both exist). Partial on `is not null`: an `=` lookup
-- implies it, and tasks with no origin stay out of the index.
-- Expand-only: an index changes no row, and code that does not know it runs as before, only slower.

create index tasks_origin_item_id on tasks(origin_item_id) where origin_item_id is not null;
