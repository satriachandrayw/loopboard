-- The filing reader (docs/design-filing-reader.md). Nothing is dropped but the old copy of a table that is rebuilt with every
-- row in it: SQLite can't widen a check. The code that is live before this ships names its columns, so it keeps working.

create table filing_suggestions_new (
  id integer primary key autoincrement,
  subject_type text not null check (subject_type in ('item', 'task')),
  subject_id integer not null,
  target_type text not null check (target_type in ('task', 'epic', 'project', 'note')),
  target_id integer not null,
  score real not null,
  rank integer not null,
  sure integer not null default 0 check (sure in (0, 1)),
  reasons text not null,
  state text not null check (state in ('open', 'auto', 'accepted', 'dismissed', 'undone', 'moved')),
  decided_by text,
  created_at integer not null,
  updated_at integer not null,
  -- 1: from the reader. The word rules leave such a row alone.
  by_reader integer not null default 0 check (by_reader in (0, 1)),
  -- What Undo needs to put the subject back, as JSON.
  detail text,
  unique (subject_type, subject_id, target_type, target_id)
);
insert into filing_suggestions_new(id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state,
  decided_by, created_at, updated_at)
  select id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, decided_by, created_at,
    updated_at from filing_suggestions;
drop table filing_suggestions;
alter table filing_suggestions_new rename to filing_suggestions;
create index filing_suggestions_state on filing_suggestions(state, subject_type);

-- A design note a suggestion may point at.
create table filing_notes (
  id integer primary key autoincrement,
  ref text not null unique check (length(ref) between 1 and 500),
  title text not null check (length(title) between 1 and 200),
  role text not null check (role in ('design', 'plan'))
);

-- What was read, so nothing is read twice. `goal` and `done_when` are the source's own words.
create table filing_reads (
  subject_type text not null check (subject_type in ('item', 'task', 'group')),
  subject_id integer not null,
  text_hash text not null,
  reads integer not null default 1,
  loose integer not null default 0 check (loose in (0, 1)),
  goal text,
  done_when text,
  read_at integer not null,
  primary key (subject_type, subject_id)
);

-- An epic, or a project with its first epic, that the reader proposes. Only a person makes it.
create table filing_proposals (
  id integer primary key autoincrement,
  project_id integer references projects(id),
  new_key text,
  new_name text,
  title text not null check (length(title) between 1 and 200),
  goal text not null,
  why text not null,
  members text not null,
  state text not null default 'open' check (state in ('open', 'accepted', 'dismissed')),
  epic_id integer references epics(id),
  decided_by text,
  created_at integer not null,
  updated_at integer not null,
  check ((project_id is null) = (new_key is not null and new_name is not null))
);
