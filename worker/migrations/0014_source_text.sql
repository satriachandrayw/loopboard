-- Source text (docs/design-source-text.md): an item keeps the text its source gave it (a GitHub issue body,
-- a Kanban card body, an Orca item description and done-means), and a task made from it takes its goal,
-- description and done when from that text while `text_from_source` is 1. A person's edit of any of the
-- three sets it to 0, and the source no longer changes them. Expand-only: code that does not know the
-- columns never reads them, and every existing task starts at 0 (nothing it shows changes).

alter table items add column body text;
alter table items add column done_means text;
alter table tasks add column text_from_source integer not null default 0 check (text_from_source in (0, 1));
