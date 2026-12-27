-- Every kind of record a gateway source can send (docs/gateway.md, On the board). Only adds: code without it never reads or
-- writes any of this.

-- What a record is, as its source said (docs/contract.md, Kinds). Null for the sources that post to /api/ingest: their kind
-- is worked out in worker/src/loopboard/kinds.py. `catch_all`: a follow-up about nothing known goes on this record's task.
alter table items add column record_kind text
  check (record_kind is null or record_kind in ('work', 'run', 'change', 'request', 'question', 'follow_up', 'context'));
alter table items add column catch_all integer;

-- A question that is answered at its source, not on the board: its page, or '' when it has none. Null: the rules of today.
alter table decisions add column answer_url text;
create index decisions_at_source on decisions(source, external_id) where answer_url is not null;
-- The record a project's notes came from.
alter table project_contexts add column record text;

-- The commands each gateway source declared (docs/contract.md, Address, key and requests), a JSON list. The task page shows
-- an action about its work only when it is in here.
create table source_commands (
  source text primary key,
  commands text not null
);

-- The addresses a record answers to. The oldest row of an address owns it; when that goes, the next one does.
create table record_addresses (
  id integer primary key autoincrement,
  address text not null,
  source text not null,
  record text not null,
  unique (address, source, record)
);
create index record_addresses_record on record_addresses(source, record);

-- What a record says it has to do with others. `seen_in`: only with `asks`, the place where the question was seen.
create table record_links (
  id integer primary key autoincrement,
  source text not null,
  record text not null,
  type text not null,
  address text not null,
  seen_in text not null default '',
  unique (source, record, type, address, seen_in)
);
create index record_links_address on record_links(address);

-- The owner's answers given at a source, until (and after) the question they are for arrives.
create table record_answers (
  id integer primary key autoincrement,
  source text not null,
  record text not null,
  ref text not null,
  address text not null,
  text text not null,
  at integer not null,
  by text not null,
  used integer not null default 0,
  unique (source, record, ref)
);
create index record_answers_address on record_answers(address);

-- A link may name a record of a source that sends no addresses by its page.
create index items_url on items(url) where url is not null;
-- The gateway's requests by project, as items_open_issues is for today's (migration 0028).
create index items_kind on items(project_id, record_kind) where record_kind is not null;
