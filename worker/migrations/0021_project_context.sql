-- A project's read-only context (GitHub issue #42): its wiki hub's summary and the hub's topic list, sent by the
-- wiki connector on /api/ingest (`contexts`). One row per project, replaced on every sync; `topics` is a JSON list of
-- {name, path, line}; `hub_path` and each topic's `path` are note paths relative to the wiki folder (the form of a
-- note doc link), null when there is no page. `synced_at` is the last ingest that sent the project.
-- Expand-only: a new table that code without it never reads or writes.
create table project_contexts (
  project_id integer primary key references projects(id),
  source text not null,
  hub_path text,
  summary text,
  topics text not null default '[]',
  synced_at integer not null
);
