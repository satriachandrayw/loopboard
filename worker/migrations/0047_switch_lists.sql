-- The list of switches of each repo, as its source last said (loopboard#136; docs/api.md, "Switches"): one row per repo and no
-- history. `list` is the last one that could be read, `read_at` when that was; both stay when a later report says it can't be
-- read (`state` failed, with `problem`). Expand-only: a new table that older code never touches, empty until a connector with
-- `[github] switches = true` runs. Undo: switch the connector off, go back to the older code, then `drop table switch_lists`.
create table switch_lists (
  repo text primary key,
  source text not null,
  project_id integer not null references projects(id),
  state text not null check (state in ('read', 'none', 'failed')),
  list text,
  others_on integer not null default 0,
  read_at integer,
  reported_at integer not null,
  problem text
);
