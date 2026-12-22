-- The one GitHub issue an Orca item claims (GitHub issue #49), as `<owner/repo>#<n>`: an issue that arrives after the
-- item joins the item's task instead of getting a second one, and the write API refuses a second task for it. The
-- index is that lookup, by issue; most items name none, so it is partial (an `=` lookup implies `is not null`).
-- Expand-only: one nullable column that code without it never reads or writes, and an index.
alter table items add column issue_ref text;
create index items_issue_ref on items(issue_ref) where issue_ref is not null;
