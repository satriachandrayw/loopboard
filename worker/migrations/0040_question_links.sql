-- Questions linked to their work (loopboard#108, docs/design-filing-reader.md, Questions). The filing reader's two tables take a
-- question (`decision`) as what is filed or read: SQLite can't widen a check, so each is rebuilt with every row in it. The
-- code that is live before this ships names its columns and never meets such a row before the new code writes one.

create table filing_suggestions_new (
  id integer primary key autoincrement,
  subject_type text not null check (subject_type in ('item', 'task', 'decision')),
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
  by_reader integer not null default 0 check (by_reader in (0, 1)),
  detail text,
  unique (subject_type, subject_id, target_type, target_id)
);
insert into filing_suggestions_new(id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state,
  decided_by, created_at, updated_at, by_reader, detail)
  select id, subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, decided_by, created_at,
    updated_at, by_reader, detail from filing_suggestions;
drop table filing_suggestions;
alter table filing_suggestions_new rename to filing_suggestions;
create index filing_suggestions_state on filing_suggestions(state, subject_type);

create table filing_reads_new (
  subject_type text not null check (subject_type in ('item', 'task', 'group', 'decision')),
  subject_id integer not null,
  text_hash text not null,
  reads integer not null default 1,
  loose integer not null default 0 check (loose in (0, 1)),
  goal text,
  done_when text,
  read_at integer not null,
  primary key (subject_type, subject_id)
);
insert into filing_reads_new(subject_type, subject_id, text_hash, reads, loose, goal, done_when, read_at)
  select subject_type, subject_id, text_hash, reads, loose, goal, done_when, read_at from filing_reads;
drop table filing_reads;
alter table filing_reads_new rename to filing_reads;

-- The choices of the question without a code that an Orca item waits on, and the questions asked in one chat around a time.
alter table items add column ask_options text;
create index decisions_asked_there on decisions(asked_ref, created_at) where asked_kind = 'orca_chat';

-- The questions with no task and no epic, newest first, without reading all of them.
create index decisions_unlinked on decisions(created_at) where task_id is null and epic_id is null;
