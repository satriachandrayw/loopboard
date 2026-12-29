-- Whether an open pull request can be merged now, as its source last said (loopboard#105): `ready`, or what it needs
-- first (`draft`, `conflict`, `checks_failed`, `checks_running`, `changes_requested`), or `unknown` when the source could
-- not be read. Null: never reported, read as unknown. Expand-only: code that does not know the column never reads it.

alter table items add column merge_state text check (merge_state in
  ('ready', 'draft', 'conflict', 'checks_failed', 'checks_running', 'changes_requested', 'unknown'));
