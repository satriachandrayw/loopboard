-- Where a decision was asked (GitHub issue #33, step 2), sent by the asks connector as `asked_in`: the kind of
-- place (`orca_chat`, `orca_worker`, `telegram`, `job`), the name its owner knows it by, and its reference (the
-- Orca chat id, the Orca dispatch id, the Telegram thread id or the job id). Reads show the kind and the name; the
-- Orca sync links an Orca worker's ask to its item's card by the dispatch id, and an Orca item's earlier codes
-- only to an ask born in the chat that posted them. Null means not known (rows from before, or no birth sent).
-- Expand-only: three nullable columns and an index that code without them never reads or writes.
alter table decisions add column asked_kind text
  check (asked_kind is null or asked_kind in ('orca_chat', 'orca_worker', 'telegram', 'job'));
alter table decisions add column asked_name text;
alter table decisions add column asked_ref text;
create index decisions_asked_ref on decisions(asked_ref) where asked_ref is not null;
