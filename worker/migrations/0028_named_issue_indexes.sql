-- Work that names a GitHub issue in its title ("fix: ... (#12)") counts as work on the issue's task even when nobody
-- filed it there (loopboard#68). The reads look it up by project and number (`reads.NAMED_AT_SQL`): the first index
-- holds the items whose title names exactly one issue, the second the issues by number (a card names no repo, so its
-- number counts only when one issue of the project has it). SQLite uses them only for these exact expressions.
-- Expand-only: two small partial indexes, no column and no row changes.
create index items_named_issue on items(project_id, cast(substr(title, instr(title, '#') + 1) as integer))
  where length(title) - length(replace(title, '#', '')) = 1
    and substr(title, instr(title, '#') - 1, 1) not glob '[A-Za-z0-9]';
create index items_issue_number on items(project_id, cast(substr(external_id, instr(external_id, '#') + 1) as integer))
  where source = 'github-issues';
