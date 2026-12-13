-- Runner queue (docs/design-runner-queue.md): one outbound queue per runner (Hermes, Orca). The owner's
-- answers, send-backs, revision requests, cancels and PR reviews (merge, send back, close) wait here for the runner that owns the task; the runner
-- pulls them and acknowledges delivered, then acted on. Loopboard never writes into the runners' systems.
-- Expand-only: one new table and its indexes; nothing existing is read, dropped or altered.

create table runner_messages (
  id integer primary key autoincrement,
  runner text not null check (runner in ('hermes', 'orca')),
  kind text not null check (kind in ('answer', 'send_back', 'revise', 'cancel', 'merge', 'close')),
  task_id integer references tasks(id),
  decision_id integer references decisions(id),
  -- What the runner acts on, in the runner's own terms: kanban:<card>, orca:<bot>#<n>, hermes-ask:<code>, or the
  -- PR itself (github:<owner>/<repo>#<n>) when Hermes acts on a PR no open runner record owns.
  target text not null,
  -- A review message's PR (github:<owner>/<repo>#<n>) and its link; `relay` is where Hermes passes it on
  -- (paperclip:<issue> for a Paperclip-owned PR, which Loopboard and Hermes only track).
  pr text,
  pr_url text,
  relay text,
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
