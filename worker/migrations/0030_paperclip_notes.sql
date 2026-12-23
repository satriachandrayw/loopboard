-- Notes to Paperclip (loopboard#72, docs/design-runner-queue.md § Notes to Paperclip): a third runner, `paperclip`,
-- and what became of a note there: its link and comment id once sent, why it still waits (`held_*`), why it was not
-- sent (`not_sent_*`), and who replied.
-- Expand-only for the code that is live: every existing column and row stays; the code before this release reads and
-- writes the same columns and never uses the new runner (and the release after it queues nothing for it until the
-- Worker var PAPERCLIP_NOTES names a project).
--
-- SQLite cannot change a check constraint in place, so the table is rebuilt under the same name with every row and
-- id, as 0012 and 0016 did; no table references runner_messages.
create table runner_messages_new (
  id integer primary key autoincrement,
  runner text not null check (runner in ('hermes', 'orca', 'paperclip')),
  kind text not null check (kind in ('answer', 'send_back', 'revise', 'cancel', 'merge', 'close', 'validate',
                                     'comment')),
  task_id integer references tasks(id),
  decision_id integer references decisions(id),
  target text not null,
  pr text,
  pr_url text,
  relay text,
  text text,
  created_by text not null,
  created_at integer not null,
  delivered_at integer,
  delivered_evidence text,
  acted_at integer,
  acted_evidence text,
  reply text,
  -- set for the paperclip runner only
  link text,
  source_ref text,
  reply_by text,
  held_at integer,
  held_reason text,
  not_sent_at integer,
  not_sent_reason text
);

insert into runner_messages_new (id, runner, kind, task_id, decision_id, target, pr, pr_url, relay, text,
                                 created_by, created_at, delivered_at, delivered_evidence, acted_at, acted_evidence,
                                 reply)
select id, runner, kind, task_id, decision_id, target, pr, pr_url, relay, text, created_by, created_at,
       delivered_at, delivered_evidence, acted_at, acted_evidence, reply
from runner_messages;

drop table runner_messages;
alter table runner_messages_new rename to runner_messages;

create index runner_messages_pending on runner_messages(runner, delivered_at, acted_at);
create index runner_messages_task_id on runner_messages(task_id);
create index runner_messages_decision_id on runner_messages(decision_id);
