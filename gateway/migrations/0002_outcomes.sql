-- What became of a command goes back to the board (docs/gateway.md, Commands). Only adds: code without it never reads these.
-- `rev` rises with every change the owner should hear of; `told` is the last one the board confirmed.
alter table commands add column rev integer not null default 0;
alter table commands add column told integer not null default 0;
create index commands_untold on commands(source, changed_at) where told < rev;
