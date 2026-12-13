-- Auto-filing (docs/design-auto-filing.md). Expand-only: two nullable columns on items and one new table;
-- nothing dropped or rebuilt. The code that is live before this ships never reads them.

-- The PR's head branch and the issue numbers its body closes (GitHub connector, `filing_hints`).
alter table items add column branch text check (branch is null or length(branch) <= 200);
alter table items add column closes text;

-- Suggestions and the record of every filing the matcher made or the owner decided on.
create table filing_suggestions (
  id integer primary key autoincrement,
  subject_type text not null check (subject_type in ('item', 'task')),
  subject_id integer not null,
  target_type text not null check (target_type in ('task', 'epic')),
  target_id integer not null,
  score real not null,
  rank integer not null,
  sure integer not null default 0 check (sure in (0, 1)),
  reasons text not null,
  state text not null check (state in ('open', 'auto', 'accepted', 'dismissed', 'undone', 'moved')),
  decided_by text,
  created_at integer not null,
  updated_at integer not null,
  check ((subject_type = 'item' and target_type = 'task') or (subject_type = 'task' and target_type = 'epic')),
  unique (subject_type, subject_id, target_type, target_id)
);

create index filing_suggestions_state on filing_suggestions(state, subject_type);
