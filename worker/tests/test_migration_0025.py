"""Migration 0025: a decision's own question task is found by its reply code through an index (GitHub issue #56,
LOOPBOARD-204).

Expand-only: one index, no row changes. The task lists' follow-ups read (`reads.FOLLOW_UPS_SQL`, a merge's later
questions and each one's `ask_task`) looks the question task up by `reply_code` alone, so without the index it read
every task once per follow-up. The test runs the real epic read on the follow-ups seed, keeps the statement, and checks
its plan and its SQLite VM steps as the tasks table grows. The ask's mirror lookups (0023) keep their own index.
"""
from loopboard import reads
from loopboard.ask_tasks import MIRROR_EPIC
from loopboard.db import Repo
from tests.test_follow_up import seed
from tests.test_migration_0002 import seeded_0001
from tests.test_migration_0023 import Logged
from tests.test_migration_0024 import steps
from tests.test_reads import NOW

UPTO = "0024_seq_and_refs_indexes.sql"
MIGRATION = "0025_task_reply_code_index.sql"
TABLES = ("projects", "epics", "items", "tasks", "events")
FOLLOW_UPS = "a.reply_code = d.reply_code"


async def test_0025_keeps_rows():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    before = {t: await repo.query(f"select * from {t} order by id") for t in TABLES}
    db.apply_migrations(upto=MIGRATION)
    assert {t: await repo.query(f"select * from {t} order by id") for t in TABLES} == before
    names = {r["name"] for r in await repo.query("select name from sqlite_master where type = 'index'")}
    assert "tasks_reply_code" in names


def plan(db, sql, args) -> str:
    return " | ".join(r["detail"] for r in db._conn.execute("explain query plan " + sql, args))


async def follow_ups_read(older: int):
    """The follow-ups seed after `older` tasks of another project (lower ids, as on production), and the follow-ups
    statement its epic read ran, with its plan and VM steps."""
    db = Logged()
    db.apply_migrations()
    repo = Repo(db)
    pid = await repo.execute("insert into projects(key, name, created_at) values ('OLD', 'OLD', 1)")
    db._conn.executemany(
        "insert into tasks(project_id, seq, key, summary, description, done_when, owner, reporter, "
        "last_activity_at, created_at, updated_at) values (?, ?, ?, 's', 'd', 'w', 'o', 'r', 1, 1, 1)",
        [(pid, i + 1, f"OLD-{i + 1}") for i in range(older)])
    await seed(repo)
    db.seen.clear()
    rows = {t["key"]: t for t in (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["tasks"]}
    assert [f["ask_task"] for f in rows["DEMO-1"]["pending"]["follow_ups"]] == ["DEMO-2", "DEMO-4"]
    sql, args = next((s, a) for s, a in db.seen if FOLLOW_UPS in s)
    return plan(db, sql, args), steps(db._conn, sql, args)


async def test_the_follow_ups_read_searches_the_index_and_stays_flat():
    p, small = await follow_ups_read(0)
    assert "SEARCH a USING INDEX tasks_reply_code (reply_code=?)" in p and "SCAN a" not in p, p
    _, big = await follow_ups_read(3000)
    assert big <= small * 1.2 + 50, (small, big)


async def test_the_mirror_lookups_keep_the_origin_item_index():
    """Both columns are indexed now; SQLite still takes `tasks_origin_item_id` for an ask's mirror task."""
    db = Logged()
    db.apply_migrations()
    p = plan(db, f"select {MIRROR_EPIC} from decisions d where d.id = ?", (1,))
    assert "SEARCH t USING INDEX tasks_origin_item_id (origin_item_id=?)" in p and "tasks_reply_code" not in p, p
