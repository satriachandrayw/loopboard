-- How a pull request stands to the release of its repo, as its source last said (loopboard#119; docs/api.md, "Not live yet"):
-- the repo's own project (its task may sit in another), its base branch, when it was opened, and for a merged one where it is
-- now. `release_role`: an open one that brings development to the live branch, or one that only brings the live branch back.
-- `release_pull`: the number of the open release pull request a waiting one is in. All null: never reported, today's rule.
-- Expand-only: code that does not know the columns never reads them.

alter table items add column release_project_id integer references projects(id);
alter table items add column release_base text;
alter table items add column release_opened_at integer;
alter table items add column release_state text check (release_state in ('waiting', 'live', 'carried', 'elsewhere'));
alter table items add column release_role text check (release_role in ('release', 'back_merge'));
alter table items add column release_pull integer;
create index items_waiting_release on items (release_state) where release_state = 'waiting';
