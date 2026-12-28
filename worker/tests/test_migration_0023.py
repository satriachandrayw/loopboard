"""Migration 0023: a task is found by its origin item through an index (GitHub issue #56).

Expand-only: one index, no row changes. The plan test runs a real ingest (a card with text, then asks, each sent
twice) and checks that every statement looking a task up by `reply_code` (an ask's mirror task) or `origin_item_id`
searches an index instead of reading every task; it fails when the index is dropped.
"""
import re

from loopboard.app import build_app
from loopboard.ask_tasks import MIRROR_EPIC
from loopboard.db import Repo
from tests.fakes.d1 import FakeD1
from tests.test_auth import NOW, add_token
from tests.test_decision_task_mirror import ask
from tests.test_ingest import T2, item, mk_epic, post
from tests.test_migration_0002 import seeded_0001

UPTO = "0022_item_change_scope.sql"
MIGRATION = "0023_task_lookup_indexes.sql"
TABLES = ("projects", "epics", "items", "tasks", "events")
LOOKUPS = ("t.reply_code = d.reply_code", "origin_item_id = (select id from items")
FULL_READ = re.compile(r"^SCAN (t|tasks)\b")  # a full read of tasks, with or without a covering index


class Logged(FakeD1):
    """FakeD1 that keeps every statement it runs, alone or in a batch."""

    def __init__(self):
        super().__init__()
        self.seen = []

    def _run_one(self, stmt):
        self.seen.append((stmt.sql, stmt.args))
        return super()._run_one(stmt)

    async def batch(self, stmts):
        self.seen += [(s.sql, s.args) for s in stmts]
        return await super().batch(stmts)


def full_reads(db, sql, args):
    plan = db._conn.execute("explain query plan " + sql, args).fetchall()
    return [r["detail"] for r in plan if FULL_READ.match(r["detail"])]


async def test_0023_keeps_rows():
    db, repo = await seeded_0001()
    db.apply_migrations(upto=UPTO)
    before = {t: await repo.query(f"select * from {t} order by id") for t in TABLES}
    db.apply_migrations(upto=MIGRATION)
    assert {t: await repo.query(f"select * from {t} order by id") for t in TABLES} == before
    names = {r["name"] for r in await repo.query("select name from sqlite_master where type = 'index'")}
    assert "tasks_origin_item_id" in names


async def logged_app():
    db = Logged()
    db.apply_migrations()
    app, repo = build_app(db=db, clock=lambda: NOW), Repo(db)
    await mk_epic(repo)
    return db, app, repo


async def test_task_lookups_search_an_index(client_for):
    db, app, repo = await logged_app()
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    card = item(external_id="t_1", epic_key="DEMO-E1", body="## Goal\n\nShip it.\n\n## Done when\n\n- tests pass")
    for at in (None, T2):  # made, then the same text again (the every-sync case)
        r = await post(client_for, app, t, [{**card, **({"last_activity_at": at} if at else {})},
                                           ask("D-1", **({"at": at} if at else {})), ask("D-2", task="DEMO-1")])
        assert r.status_code == 200, r.text
    looked_up = [(sql, args) for sql, args in db.seen if any(k in sql for k in LOOKUPS)]
    looked_up.append((f"select {MIRROR_EPIC} from decisions d where d.id = ?", (1,)))  # the answer route's read
    assert len(looked_up) >= 6  # the mirror reads and the text-from-source pair both ran
    assert {sql: full_reads(db, sql, args) for sql, args in looked_up if full_reads(db, sql, args)} == {}


async def test_an_issues_text_finds_its_pr_task_by_id(client_for):
    """The issue text going to the task of a linked pull request reads that task's origin item by id, never every
    pull request item (`SEARCH items ... (source=?)`)."""
    db, app, repo = await logged_app()
    t = await add_token(repo, name="issues", scopes="ingest", source="github-issues")
    r = await post(client_for, app, t, [item(external_id="o/r#8", project_key="DEMO", own_task=True, body="Fix it.")],
                   source="github-issues")
    assert r.status_code == 200, r.text
    to_pr = [(sql, args) for sql, args in db.seen if "l.source = 'github-issues'" in sql]
    # The event and the update of the pull request's task, those of the issue's own task, and the shared text (task_fill).
    assert len([sql for sql, _ in to_pr if "min(l.id)" in sql]) == 2 and len(to_pr) == 5
    for sql, args in to_pr:
        plan = [r["detail"] for r in db._conn.execute("explain query plan " + sql, args).fetchall()]
        assert not [d for d in plan if re.match(r"(SCAN|SEARCH) items\b.*\(source=\?\)$", d)], plan
