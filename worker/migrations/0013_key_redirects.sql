-- Old keys of tasks and epics moved to another project (docs/design-project-moves.md). A read or write that
-- names an old key gets the row it moved to, ingest follows an old title-prefix key, and a project never
-- hands an old key out again (`project_id` and `seq` are the old ones). Expand-only: code that does not
-- know the table never reads it.

create table key_redirects (
  old_key text primary key,
  subject_type text not null check (subject_type in ('task', 'epic')),
  subject_id integer not null,
  project_id integer not null references projects(id),
  seq integer not null,
  created_at integer not null
);

create index key_redirects_project on key_redirects(subject_type, project_id);
