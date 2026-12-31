-- A question its agent marked as optional (loopboard#122; docs/api.md, "Optional questions"): it stands in Needs you under Later
-- and counts nowhere as waiting on the owner. 0 for every question so far. Expand-only: code that does not know the column never
-- reads or writes it, and then shows such a question as any other.
alter table decisions add column optional integer not null default 0 check (optional in (0, 1));
