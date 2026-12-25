-- How each source's runs go (docs/contract.md, `run.report`): one row per source, kept up to date by its own reports.
-- `last_heard_at` is the last report of any outcome, `last_good_at` the last run that was good or partly good.
-- `skipped` is JSON `[{id, reason}]`, the first ones of `skipped_total`. Whether a source is quiet is never stored: it is
-- worked out when the page is read (source_runs.py). Expand-only: a new table that code without it never touches.
create table source_runs (
  source text primary key,
  first_heard_at integer not null,
  last_heard_at integer not null,
  last_good_at integer,
  outcome text not null check (outcome in ('good', 'partly_good', 'failed', 'off')),
  reason text,
  records integer,
  skipped_total integer not null default 0,
  skipped text,
  every_minutes integer
);
