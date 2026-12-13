-- Runner queue (docs/design-runner-queue.md): one outbound queue per runner (Hermes, Orca). The owner's
-- answers, send-backs, revision requests and cancels wait here for the runner that owns the task; the runner
-- pulls them and acknowledges delivered, then acted on. Loopboard never writes into the runners' systems.
-- Expand-only: one new table and its indexes; nothing existing is read, dropped or altered.

create table runner_messages (
  id integer primary key autoincrement,
  runner text not null check (runner in ('hermes', 'orca')),
  kind text not null check (kind in ('answer', 'send_back', 'revise', 'cancel')),
  task_id integer references tasks(id),
  decision_id integer references decisions(id),
  -- What the runner acts on, in the runner's own terms: kanban:<card>, orca:<bot>#<n>, hermes-ask:<code>.
  target text not null,
  text text,
  created_by text not null,
  created_at integer not null,
  delivered_at integer,
  delivered_evidence text,
  acted_at integer,
  acted_evidence text
);

create index runner_messages_pending on runner_messages(runner, delivered_at, acted_at);
create index runner_messages_task_id on runner_messages(task_id);
create index runner_messages_decision_id on runner_messages(decision_id);
