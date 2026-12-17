"""Migration 0016: the runner queue takes a `comment` kind (the nudge, docs/design-task-page-f.md § The nudge).

SQLite cannot change a check constraint in place, so `runner_messages` is rebuilt under the same name, as 0012 did:
every row, id and the id sequence survive, and its three indexes come back."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO = "0015_progress.sql"
MIGRATION = "0016_comment_kind.sql"
OLD_KINDS = ("answer", "send_back", "revise", "cancel", "merge", "close", "validate")


async def seeded_0015():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    return db, repo


async def test_0016_keeps_every_message_row_and_id():
    db, repo = await seeded_0015()
    tid = (await repo.first("select id from tasks"))["id"]
    for n, kind in enumerate(OLD_KINDS, start=1):
        await repo.execute(
            "insert into runner_messages(runner, kind, task_id, target, pr, pr_url, relay, text, created_by, "
            "created_at, delivered_at, delivered_evidence, acted_at, acted_evidence, reply) "
            "values ('orca', ?, ?, 'orca:helper#7', ?, ?, ?, ?, 'human:o', ?, ?, ?, ?, ?, ?)",
            (kind, tid, f"github:o/r#{n}" if kind == "merge" else None, None, None, f"text {n}", n,
             n + 1 if n % 2 else None, "turn queued" if n % 2 else None, n + 2 if n % 3 == 0 else None,
             "done" if n % 3 == 0 else None, "reply" if kind == "validate" else None))
    await repo.execute("delete from runner_messages where kind = 'close'")  # a gap in the ids must survive too
    before = await repo.query("select * from runner_messages order by id")
    tasks_before = await repo.query("select * from tasks order by id")
    db.apply_migrations(upto=MIGRATION)
    assert await repo.query("select * from runner_messages order by id") == before
    assert await repo.query("select * from tasks order by id") == tasks_before
    indexes = {r["name"] for r in await repo.query(
        "select name from sqlite_master where type = 'index' and tbl_name = 'runner_messages'")}
    assert {"runner_messages_pending", "runner_messages_task_id", "runner_messages_decision_id"} <= indexes
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) "
                       "values ('orca', 'comment', ?, 'orca:helper#7', 'Use the short copy', 'human:o', 9)", (tid,))
    assert (await repo.first("select max(id) as n from runner_messages"))["n"] == len(OLD_KINDS) + 1  # sequence


async def test_0016_accepts_comment_and_refuses_unknown():
    db, repo = await seeded_0015()
    ins = ("insert into runner_messages(runner, kind, target, text, created_by, created_at) "
           "values ('hermes', ?, 'kanban:t_1', 'x', 'human:o', 1)")
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(ins, ("comment",))  # before 0016 the kind is unknown
    db.apply_migrations(upto=MIGRATION)
    await repo.execute(ins, ("comment",))
    for kind in OLD_KINDS:
        await repo.execute(ins, (kind,))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(ins, ("chat",))
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("insert into runner_messages(runner, kind, target, created_by, created_at) "
                           "values ('paperclip', 'comment', 'x', 'human:o', 1)")
