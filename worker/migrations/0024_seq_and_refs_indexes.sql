-- The ingest's per-project read of the highest task number and the open tasks with refs, through indexes (GitHub
-- issue #56). It read every task and every moved key on every sync to find two short answers.
-- key_redirects_seq: the highest moved task number of a project is the last entry of this index (one row read).
-- tasks_refs: only tasks that carry refs (about 3% of tasks), by project; the read names `refs != '[]'` exactly,
-- which lets SQLite use this partial index.
-- Expand-only: two indexes, no row changes; code that does not know them runs as before, only slower.

create index key_redirects_seq on key_redirects(subject_type, project_id, seq);
create index tasks_refs on tasks(project_id) where refs != '[]';
