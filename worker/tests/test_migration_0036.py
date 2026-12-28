"""Migration 0036: a task may say that it fits no epic. Every row stays, and the code that is live keeps writing."""
import sqlite3

import pytest

from tests.test_migration_0002 import seeded_0001


async def test_0036_only_adds_an_empty_column():
    db, repo = await seeded_0001()
    db.apply_migrations(upto="0035_answers.sql")
    before = await repo.query("select * from tasks order by id")
    db.apply_migrations(upto="0036_no_epic.sql")
    after = await repo.query("select * from tasks order by id")
    assert before and after == [{**r, "no_epic": None} for r in before]
    with pytest.raises(sqlite3.IntegrityError):
        await repo.execute("update tasks set no_epic = 2")
