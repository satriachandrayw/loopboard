"""Migration 0031 adds one nullable column: every message stays, and the code that is live keeps writing (loopboard#73)."""
from tests.test_migration_0002 import seeded_0001


async def test_0031_keeps_every_message():
    db, repo = await seeded_0001()
    db.apply_migrations(upto="0030_paperclip_notes.sql")
    tid = (await repo.first("select id from tasks"))["id"]
    add = ("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) "
           "values ('paperclip', 'comment', ?, 'paperclip:OPS-1', 'x', 'human:o', 9)")
    await repo.execute(add, (tid,))
    (before,) = await repo.query("select * from runner_messages")
    db.apply_migrations(upto="0031_card_answers.sql")
    await repo.execute(add, (tid,))
    rows = await repo.query("select * from runner_messages order by id")
    assert rows[0] == {**before, "card_answer": None} and len(rows) == 2
