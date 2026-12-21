"""Migration 0024 and the two ingest reads it serves (GitHub issue #56, part 3).

The ingest reads, per project, the highest task seq and the open tasks with refs, and the stored items an item
claims. Both read through an index now, so their cost stays flat as the tables grow: the test runs a real ingest,
keeps the two statements it ran, then counts SQLite VM steps for each on the same data and after adding thousands of
tasks, moved keys and items. Reading every task of the project or every item grows the steps with the tables.
"""
from tests.test_auth import add_token
from tests.test_ingest import item, post
from tests.test_migration_0002 import seeded_0001
from tests.test_migration_0023 import logged_app

UPTO = "0023_task_lookup_indexes.sql"
MIGRATION = "0024_seq_and_refs_indexes.sql"
TABLES = ("projects", "epics", "items", "tasks", "events")
READS = {"seq and refs": "'seq' as kind", "claimed items": "as origin_source"}


async def test_0024_keeps_rows():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    before = {t: await repo.query(f"select * from {t} order by id") for t in TABLES}
    db.apply_migrations(upto=MIGRATION)
    assert {t: await repo.query(f"select * from {t} order by id") for t in TABLES} == before
    names = {r["name"] for r in await repo.query("select name from sqlite_master where type = 'index'")}
    assert {"key_redirects_seq", "tasks_refs"} <= names


def steps(conn, sql, args) -> int:
    n = [0]

    def tick():
        n[0] += 1

    conn.set_progress_handler(tick, 1)
    try:
        conn.execute(sql, args).fetchall()
    finally:
        conn.set_progress_handler(None, 1)
    return n[0]


def grow(conn, n=3000):
    """Thousands of tasks (no refs) and moved keys in the read's project, and items of another source."""
    pid = conn.execute("select id from projects where key = 'DEMO'").fetchone()[0]
    conn.executemany(
        "insert into tasks(project_id, seq, key, summary, description, done_when, owner, reporter, "
        "last_activity_at, created_at, updated_at) values (?, ?, ?, 's', 'd', 'w', 'o', 'r', 1, 1, 1)",
        [(pid, 1000 + i, f"DEMO-{1000 + i}") for i in range(n)])
    conn.executemany("insert into key_redirects(old_key, subject_type, subject_id, project_id, seq, created_at) "
                     "values (?, 'task', 1, ?, ?, 1)", [(f"DEMO-{9000 + i}", pid, 9000 + i) for i in range(n // 10)])
    conn.executemany("insert into items(source, external_id, filing, title, status_category, last_activity_at, "
                     "created_at, updated_at) values ('github', ?, 'unfiled', 't', 'todo', 1, 1, 1)",
                     [(f"o/r#{i}",) for i in range(n)])


async def test_the_reads_stay_flat_as_the_tables_grow(client_for):
    db, app, repo = await logged_app()
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    await post(client_for, app, t, [item(external_id="t_0", project_key="DEMO", own_task=True)])
    r = await post(client_for, app, t, [item(external_id="t_1", project_key="DEMO", own_task=True,
                                             claims=["kanban:t_0", "github:o/r#5"])])
    assert r.status_code == 200, r.text
    ran = {name: next((s, a) for s, a in db.seen if mark in s) for name, mark in READS.items()}
    small = {name: steps(db._conn, *ran[name]) for name in READS}
    grow(db._conn)
    big = {name: steps(db._conn, *ran[name]) for name in READS}
    assert {name: big[name] for name in READS if big[name] > small[name] * 1.2 + 50} == {}, (small, big)
    plans = {name: " | ".join(r["detail"] for r in db._conn.execute("explain query plan " + s, a))
             for name, (s, a) in ran.items()}
    assert "tasks_refs" in plans["seq and refs"] and "key_redirects_seq" in plans["seq and refs"], plans
    assert "SEARCH i USING INDEX sqlite_autoindex_items_1 (source=? AND external_id=?)" in plans["claimed items"], plans
