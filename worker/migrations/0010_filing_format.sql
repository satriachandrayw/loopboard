-- 0010 Filing format (docs/design-filing-format.md). Expand-only: nullable columns on tasks, epics and items;
-- nothing dropped or rebuilt. The code that is live before this ships never reads them.
--
-- change_type is the kind of change the work makes (enhancement, bug, tech-debt, chore, security). It is
-- not tasks.type (task or bug, the task's own kind) and not tasks.work_kind (code or other, the review
-- rule). Its class (Initiative for enhancement, Operational for the rest) is derived, never stored.
-- change_type_source says who set it: a source label, a pull request's commit prefix, the AI pass, or a
-- person (manual, never overwritten). change_type_confidence is the AI's probability (null otherwise).

alter table tasks add column change_type text
  check (change_type is null or change_type in ('enhancement', 'bug', 'tech-debt', 'chore', 'security'));
alter table tasks add column change_type_source text
  check (change_type_source is null or change_type_source in ('label', 'commit_prefix', 'ai', 'manual'));
alter table tasks add column change_type_confidence real
  check (change_type_confidence is null or (change_type_confidence >= 0 and change_type_confidence <= 1));
-- The older task of the same routine this per-revision task repeats (cron, flag only).
alter table tasks add column likely_duplicate_of integer references tasks(id);

alter table epics add column change_type text
  check (change_type is null or change_type in ('enhancement', 'bug', 'tech-debt', 'chore', 'security'));
alter table epics add column change_type_source text
  check (change_type_source is null or change_type_source in ('label', 'commit_prefix', 'ai', 'manual'));
alter table epics add column change_type_confidence real
  check (change_type_confidence is null or (change_type_confidence >= 0 and change_type_confidence <= 1));

-- The source's labels (GitHub issue and pull request labels, a JSON list) and the task or epic key the
-- source named for the item (the title prefix the connector split off).
alter table items add column labels text;
alter table items add column named_key text check (named_key is null or length(named_key) <= 20);
