-- A task that belongs to no epic says so (docs/design-filing-format.md). Null: nobody has said, so a missing epic is a gap.
-- 1: it fits no epic. 0: a person said that it does need one. Only adds: code without it never reads this.
alter table tasks add column no_epic integer check (no_epic in (0, 1));
