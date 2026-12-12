-- Lifecycle evidence (docs/design-lifecycle-evidence.md). Expand-only: one new table, one nullable column on
-- tasks and a copy of the epics' URL columns; nothing dropped or rebuilt. The code that is live before this
-- ships never reads doc_links or work_kind.

create table doc_links (
  id integer primary key autoincrement,
  subject_type text not null check (subject_type in ('epic', 'task')),
  subject_id integer not null,
  kind text not null check (kind in ('note', 'url')),
  ref text not null check (length(ref) between 1 and 500),
  title text not null check (length(title) between 1 and 200),
  role text not null check (role in ('design', 'plan', 'artifact', 'adr', 'research', 'other')),
  added_by text not null,
  added_at integer not null,
  unique (subject_type, subject_id, role, ref)
);

create index doc_links_subject on doc_links(subject_type, subject_id);

alter table tasks add column work_kind text check (work_kind is null or work_kind in ('code', 'other'));

-- The epics' URL columns as doc links (the columns stay).
insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at)
  select 'epic', id, 'url', trim(spec_url), substr(trim(spec_url), 1, 200), 'design', 'migration',
         cast(strftime('%s', 'now') as integer)
  from epics where spec_url is not null and trim(spec_url) != '';
insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at)
  select 'epic', id, 'url', trim(plan_url), substr(trim(plan_url), 1, 200), 'plan', 'migration',
         cast(strftime('%s', 'now') as integer)
  from epics where plan_url is not null and trim(plan_url) != '';
insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at)
  select 'epic', id, 'url', trim(home_url), substr(trim(home_url), 1, 200), 'other', 'migration',
         cast(strftime('%s', 'now') as integer)
  from epics where home_url is not null and trim(home_url) != '';
