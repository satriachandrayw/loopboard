"""Migration 0032 only adds a table: every row of every other table stays as it was."""
from tests.test_migration_0002 import seeded_0001


async def test_0032_only_adds_its_table():
    db, repo = await seeded_0001()
    db.apply_migrations(upto="0031_card_answers.sql")

    async def dump():
        names = [r["name"] for r in await repo.query(
            "select name from sqlite_master where type = 'table' and name not like 'sqlite_%' order by name")]
        return {n: await repo.query(f"select * from {n}") for n in names}
    before = await dump()
    db.apply_migrations(upto="0032_source_runs.sql")
    after = await dump()
    assert after.pop("source_runs") == [] and after == before
