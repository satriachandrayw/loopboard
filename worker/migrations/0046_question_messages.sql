-- What the owner answered, or asked back, on the board about a question in words (loopboard#130; docs/api.md, "Answering a
-- question in words"). A question with a D-code keeps its answer on its decision; this table holds the rest, and every message
-- he wrote without answering. One row per message, for a task or an epic, with the queue's message or the gateway's command
-- that carries it.
-- Expand-only: a new table. The code that is live before this release never reads or writes it.
create table question_messages (
  id integer primary key autoincrement,
  task_id integer references tasks(id),
  epic_id integer references epics(id),
  kind text not null check (kind in ('answer', 'ask')),
  question text not null,
  reply_code text,
  text text not null,              -- his own words, or the choice he picked
  agent text,                      -- the agent responsible, null when nobody had the task
  through text,                    -- the front-desk agent, when the message went to it first
  message_id integer references runner_messages(id),
  command text,                    -- the gateway's command, when its source is on the gateway
  created_by text not null,
  created_at integer not null,
  -- an answer only
  waits_on text,                   -- who the task or epic waits on since
  was text,                        -- the question as it was stored (JSON), to open it again when the answer does not arrive
  item_id integer references items(id),  -- a question the board worked out from a record: that record, and how it stood
  seen text,
  returned_at integer,             -- the answer did not arrive, so the question is open again
  check ((task_id is null) <> (epic_id is null))
);
create index question_messages_task_id on question_messages(task_id);
create index question_messages_epic_id on question_messages(epic_id);
create index question_messages_message_id on question_messages(message_id);
