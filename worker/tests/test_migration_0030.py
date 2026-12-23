"""Migration 0030: the runner queue takes the `paperclip` runner and what became of a note there (loopboard#72). The
table is rebuilt under the same name, as 0012 and 0016 did: every row, id and index survives."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001

UPTO, MIGRATION = "0029_decision_card.sql", "0030_paperclip_notes.sql"
NEW = {"link", "source_ref", "reply_by", "held_at", "held_reason", "not_sent_at", "not_sent_reason"}


async def test_0030_keeps_every_message_and_takes_the_new_runner():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    tid = (await repo.first("select id from tasks"))["id"]
    old = ("insert into runner_messages(runner, kind, task_id, target, pr, pr_url, relay, text, created_by, created_at, "
           "delivered_at, delivered_evidence, acted_at, acted_evidence, reply) "
           "values (?, ?, ?, 'x:1', 'p', 'u', 'r', ?, 'human:o', ?, 2, 'd', 3, 'a', 'said')")
    for n, (runner, kind) in enumerate((("orca", "comment"), ("hermes", "answer"), ("hermes", "merge")), 1):
        await repo.execute(old, (runner, kind, tid, f"text {n}", n))
    await repo.execute("delete from runner_messages where kind = 'answer'")  # a gap in the ids survives too
    before = await repo.query("select * from runner_messages order by id")
    note = ("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) "
            "values (?, 'comment', ?, 'paperclip:OPS-1', 'x', 'human:o', 9)")
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(note, ("paperclip", tid))
    db.apply_migrations(upto=MIGRATION)
    after = await repo.query("select * from runner_messages order by id")
    assert [{k: v for k, v in r.items() if k not in NEW} for r in after] == before
    assert all(set(r) - set(before[0]) == NEW and all(r[k] is None for k in NEW) for r in after)
    # the code that is live still writes its own rows, unchanged
    await repo.execute(old, ("orca", "comment", tid, "text 4", 4))
    await repo.execute(note, ("paperclip", tid))
    assert (await repo.first("select max(id) as n from runner_messages"))["n"] == 5
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute(note, ("slack", tid))
    names = {r["name"] for r in await repo.query(
        "select name from sqlite_master where type = 'index' and tbl_name = 'runner_messages'")}
    assert {"runner_messages_pending", "runner_messages_task_id", "runner_messages_decision_id"} <= names
