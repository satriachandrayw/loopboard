-- Plugins (docs/plugins.md): the newest report of each, one row per plugin and no history. `made_at` is when the sender
-- collected it, `arrived_at` when it came in. Expand-only: a new table that code without plugins never touches, and that is
-- neither read nor written while the setting PLUGINS is empty.
create table plugin_reports (
  plugin text primary key,
  made_at integer not null,
  arrived_at integer not null,
  report text not null check (length(cast(report as blob)) <= 65536)
);
