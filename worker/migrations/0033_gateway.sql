-- The board's end of the gateway (docs/gateway.md). Only adds: code without it never touches these.

-- Per record of a gateway source, the last message the board used. It is written in the same transaction as the change
-- itself, so a message that arrives twice, or late, does nothing. `record` is '' for the source's run reports.
create table gateway_records (
  source text not null,
  record text not null,
  seq integer not null,
  message text not null,
  primary key (source, record)
);

create trigger gateway_records_seq before update of seq on gateway_records
when new.seq <= old.seq
begin
  select raise(abort, 'gateway: already used');
end;

-- `started_at`: when the run of the last report started, if it said so. `via_gateway`: that report came through the gateway,
-- where the source has its key. `gateway_on`: whether the gateway last said it is switched on there.
alter table source_runs add column started_at integer;
alter table source_runs add column via_gateway integer not null default 0;
alter table source_runs add column gateway_on integer not null default 1;
