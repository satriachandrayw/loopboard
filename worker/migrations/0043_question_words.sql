-- Which tasks had their question, how to answer it, or title changed by hand (loopboard#121; docs/api.md, "Ask task words"): the
-- words of a question's own task follow its source except those. `events` has no index by task, so each look would read all of it;
-- this one holds only such edits. Expand-only: an index, which code that does not know the rule never uses.
create index events_words_by_hand on events(subject_id)
  where subject_type = 'task' and kind = 'task.updated' and json_extract(payload, '$.follows') is null
    and coalesce(json_extract(payload, '$.question'), json_extract(payload, '$.answer_how'), json_extract(payload, '$.summary')) is not null;
