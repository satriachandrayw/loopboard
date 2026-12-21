-- What a merged pull request changes (GitHub issue #46): `docs`, `tests`, `docs_tests` or `code`, from its file
-- list (docs/connectors.md, GitHub). A pull request that changes only docs or tests has nothing to release, so
-- the ingest reads it live once merged. Null when the connector did not send it: today's rule (live once a live
-- branch has its merge commit). Expand-only: code that does not know the column never reads it.

alter table items add column change_scope text check (change_scope in ('docs', 'tests', 'docs_tests', 'code'));
