-- Runner progress (docs/design-task-page-f.md, Part A): the plain lines a runner writes on its own record
-- (an Orca bot's comment or a worker's report subject, a Kanban card's comment, result or block reason),
-- sent by the connectors on the item they belong to. One row per (item, the source's own id for the line),
-- so a line re-sent by every sync is stored once. The line is the record: no event row is written for it.
-- Expand-only: a new table that code without it never reads.

create table progress (
  id integer primary key,
  item_id integer not null references items(id),
  ref text not null,
  at integer not null,
  by text not null,
  kind text not null check (kind in ('comment', 'report', 'result', 'blocked')),
  text text not null check (length(text) between 1 and 300),
  created_at integer not null,
  unique (item_id, ref)
);
create index progress_item_at on progress (item_id, at);
