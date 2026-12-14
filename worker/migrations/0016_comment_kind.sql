-- The nudge (docs/design-task-page-f.md § The nudge, GitHub issue #17): the owner's short note from the task page
-- reaches the agent that owns the task through the runner queue, as a new kind, `comment`.
-- Expand-only for the code that is live: every existing column and row stays; the code before this release reads
-- and writes the same columns and never sends the new kind (and the release after it refuses `comment` until the
-- Worker var NUDGE_ENABLED is "true").
--
-- SQLite cannot change a check constraint in place, so the table is rebuilt under the same name with every row and
-- id, as 0012 did; no table references runner_messages.
create table runner_messages_new (
  id integer primary key autoincrement,
  runner text not null check (runner in ('hermes', 'orca')),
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
  reply text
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
