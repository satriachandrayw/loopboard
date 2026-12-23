-- Answers to question cards (loopboard#73, docs/design-runner-queue.md § Answers to cards): what the delivery script is to
-- press, kept with the queued answer as JSON `{id, version, kind, url, action, options, reason, answers}`.
-- Null for every other message. Expand-only: one nullable column that code without it never touches.
alter table runner_messages add column card_answer text;
