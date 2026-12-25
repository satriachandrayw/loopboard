-- The gateway's own database (docs/gateway.md). Nothing here is on the board, and the board never reads it.

-- One row per connector. `declaration` fields are what it said it can do. `rev` guards every change to one source: a
-- writer raises it by one from the value it read, so of two requests at the same moment one starts again (trigger below).
-- `seq` is the last place given out in the source's line. It follows the clock in milliseconds, so it still rises after the
-- database was put back to an earlier moment.
create table sources (
  source text primary key,
  label text not null,
  every_minutes integer not null,
  commands text not null default '[]',
  can_look_up integer not null default 0,
  switched_on integer not null default 1,
  rev integer not null default 0,
  seq integer not null default 0,
  listed_at integer,
  report_started integer,
  created_at integer not null
) without rowid;

create trigger sources_rev before update of rev on sources
when new.rev != old.rev + 1
begin
  select raise(abort, 'gateway: source moved');
end;

-- Only the fingerprint of a key. Two may be live at once.
create table keys (
  hash text primary key,
  source text not null references sources(source),
  name text not null,
  created_at integer not null,
  revoked_at integer
) without rowid;

-- Every message as it came, with the answer it got. state: `waiting` (to be passed to the board), `used`, `aside`, or
-- `dismissed` (set aside, and somebody took the notice off the page; `aside_at` is when).
-- `subject` is what it is about: `r:<record id>`, `listing`, `run`, or `#<hash>` when that cannot be told.
create table messages (
  source text not null,
  id text not null,
  type text,
  subject text not null,
  version integer,
  seq integer not null,
  at integer not null,
  body text not null,
  answer text not null,
  state text not null check (state in ('waiting', 'used', 'aside', 'dismissed')),
  tries integer not null default 0,
  due integer not null,
  reason text,
  aside_by text,
  aside_at integer,
  primary key (source, id)
) without rowid;
create index messages_waiting on messages(source, due, seq) where state = 'waiting';
create index messages_aside on messages(source, subject) where state = 'aside';

-- What was dismissed last about each subject. The same fault does not bring its notice back: the same or an older version of the
-- record or, where no version can be read, the same reason. `aside_by` says who had set it aside.
create table dismissals (
  source text not null,
  subject text not null,
  version integer,
  reason text not null,
  aside_by text not null,
  primary key (source, subject)
) without rowid;

-- What the gateway holds of each record, to answer listings and to tell old from new. `fingerprint` is null once the record
-- is gone or was closed by a listing.
create table records (
  source text not null,
  id text not null,
  version integer not null,
  fingerprint text,
  is_open integer not null,
  at integer not null,
  primary key (source, id)
) without rowid;

-- A listing that would close too much. `before`: only records untouched since then may close.
create table holds (
  source text primary key,
  code text not null,
  listing_id text not null,
  before integer not null,
  at integer not null,
  open_records integer not null,
  ids text not null
) without rowid;

create table commands (
  id text primary key,
  source text not null,
  seq integer not null,
  kind text not null,
  record text,
  body text not null,
  at integer not null,
  expires integer not null,
  status text not null check (status in ('waiting', 'unsure', 'delivered', 'acted', 'not_sent')),
  lease text,
  until integer not null default 0,
  delivered_at integer,
  evidence text,
  reason text,
  link text,
  ref text,
  reply text,
  reply_by text,
  changed_at integer not null
) without rowid;
create index commands_line on commands(source, seq) where status in ('waiting', 'unsure');
create index commands_delivered on commands(source, delivered_at) where status = 'delivered';

-- What a person or an agent did on the Sources page.
create table actions (
  n integer primary key,
  at integer not null,
  source text not null,
  who text not null,
  what text not null,
  detail text
);
