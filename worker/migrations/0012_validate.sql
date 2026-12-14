-- Ask to validate and Confirm done on linked tasks (docs/design-runner-queue.md "Validate", GitHub issue #6).
-- Expand-only for the code that is live: every existing column and row stays; the code before this release
-- reads and writes the same columns and never sends the new kind.
--
-- 1. runner_messages takes a new kind, `validate` (the owner asks the owning agent to check each acceptance
--    criterion), and a `reply`: the agent's answer, sent with its acted ack and shown on the task. SQLite cannot
--    change a check constraint in place, so the table is rebuilt under the same name with every row and id (the
--    0002 `relations` rebuild did the same); no table references runner_messages.
create table runner_messages_new (
  id integer primary key autoincrement,
  runner text not null check (runner in ('hermes', 'orca')),
  kind text not null check (kind in ('answer', 'send_back', 'revise', 'cancel', 'merge', 'close', 'validate')),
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
                                 created_by, created_at, delivered_at, delivered_evidence, acted_at, acted_evidence)
select id, runner, kind, task_id, decision_id, target, pr, pr_url, relay, text, created_by, created_at,
       delivered_at, delivered_evidence, acted_at, acted_evidence
from runner_messages;

drop table runner_messages;
alter table runner_messages_new rename to runner_messages;

create index runner_messages_pending on runner_messages(runner, delivered_at, acted_at);
create index runner_messages_task_id on runner_messages(task_id);
create index runner_messages_decision_id on runner_messages(decision_id);

-- 2. A human confirmed a linked task done (POST /api/tasks/{key}/confirm-done): from then on its status is done
--    whatever its links say. Its own column, so the mirror tasks of decided asks (done and confirmed, with an ask
--    item still open) keep following their links.
alter table tasks add column done_over_links_at integer;
