-- Answering a gateway source's question on the board (docs/gateway.md, Answers). Only adds: code without it never reads these.

-- `said`: the question as its source last sent it (docs/contract.md, question), with its `form`. While an answer is on its
-- way the shown question stays as it was answered, so this is where a change waits.
alter table decisions add column said text;
-- `sent`: the newest answer the board handed to the gateway and what became of it. The gateway keeps the line, not the board.
alter table decisions add column sent text;
