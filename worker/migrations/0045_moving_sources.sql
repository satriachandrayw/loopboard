-- What a source needs that moves to the gateway and changes all day (docs/gateway.md). Only adds: code without it never
-- reads or writes any of this, and nothing is in it until a source on the gateway sends something.

-- The source's own id of a piece of work that the board knows by another name (gateway.py, _name): `7`, where people see
-- `helper#7`. Null for every record whose id is its name, and for all that do not use the gateway.
alter table items add column record text;
create index items_record on items(source, record) where record is not null;

-- A record that is not on a task yet, whole as it was sent, so that the board can try again by itself once the task, epic or
-- project it names is there. The gateway sends only changes, so nobody else would. `tried`: what was found at the last try.
create table record_waits (
  source text not null,
  record text not null,
  seq integer not null,
  at integer not null,
  body text not null,
  tried text not null default '',
  primary key (source, record)
);

-- A question asked on a record without its code (docs/contract.md, asked_here). `code`: the question it turned out to be.
create table record_asks (
  address text primary key,
  source text not null,
  record text not null,
  place text not null,
  at integer not null,
  options text not null default '[]',
  open integer not null default 0,
  code text
);
create index record_asks_at on record_asks(at);
create index record_asks_record on record_asks(source, record);

-- The owner's commands to sources on the gateway, one row each, for the lists that ask what is still on its way
-- (the task's history has every step). `kind` in the board's own words. `rev`: the gateway's count of the last news used.
create table source_messages (
  id integer primary key autoincrement,
  command text not null unique,
  source text not null,
  task_id integer references tasks(id),
  kind text not null,
  record text,
  pr text,
  text text,
  created_at integer not null,
  rev integer not null default 0,
  reason text,
  delivered_at integer,
  acted_at integer,
  not_sent_at integer,
  reply text
);
create index source_messages_task on source_messages(task_id);
