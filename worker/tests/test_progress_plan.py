"""The progress-line insert finds each line's item through the items key (GitHub issue #56): one lookup per line,
never every item of the source read once per line."""
from loopboard.app import build_app
from loopboard.db import Repo
from tests.test_auth import NOW, add_token
from tests.test_ingest import item, line, post
from tests.test_migration_0023 import Logged


async def test_progress_lines_look_their_item_up_by_key(client_for):
    db = Logged()
    db.apply_migrations()
    app, repo = build_app(db=db, clock=lambda: NOW), Repo(db)
    t = await add_token(repo, name="bot", scopes="ingest", source="orca")
    r = await post(client_for, app, t, [item(external_id="a", progress=[line("e1"), line("e2", "Second.")]),
                                       item(external_id="b", progress=[line("e1")])], source="orca")
    assert r.status_code == 200, r.text
    [(sql, args)] = [(s, a) for s, a in db.seen if "into progress" in s]
    plan = [r["detail"] for r in db._conn.execute("explain query plan " + sql, args).fetchall()]
    assert plan[0].startswith("SCAN j"), plan  # the lines outside, the items looked up
    assert any(d.startswith("SEARCH i ") and "(source=? AND external_id=?)" in d for d in plan), plan
    assert (await repo.first("select count(*) as n from progress"))["n"] == 3
