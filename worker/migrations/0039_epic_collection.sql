-- An epic that is a collection of small fixes says so itself (loopboard#107): it and its tasks need no design or plan.
-- 1: a collection; null or 0: an ordinary epic. Expand-only: code that does not know the column never reads it.

alter table epics add column collection integer check (collection in (0, 1));
