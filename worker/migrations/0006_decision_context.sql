-- Decision context (docs/api.md, Decisions). Expand-only: three new columns on decisions, nothing dropped
-- or rebuilt. An existing decision reads as having no context (null, not drafted); the code that is live
-- before this ships never selects these columns by name.

alter table decisions add column context text check (context is null or length(context) <= 1000);
alter table decisions add column context_source text check (context_source is null or length(context_source) <= 200);
alter table decisions add column context_drafted integer not null default 0 check (context_drafted in (0, 1));
