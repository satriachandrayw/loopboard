"""After a rewrite (or a person's edit) a task's original text stays reachable, and a task whose text no longer
follows its source says so on its page, with the source's link (round 5 of issue #13)."""
import importlib.util
import json
import sys
from pathlib import Path

from loopboard.reads import _sync_change
from tests.screen import as_before
from tests.test_auth import add_token, bearer
from tests.test_ingest_source_text import URL, app_for, issue, task_of

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rewrite_text.py"
spec = importlib.util.spec_from_file_location("rewrite_text_for_reads", SCRIPT)
rw = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(SCRIPT.parent))
spec.loader.exec_module(rw)

NEW = {"goal": "Cards explain themselves.", "description": "Each card shows its source's text.",
       "done_when": "- A card shows it.\nCheck: open a card."}


async def _read(app, client_for, repo, key, **params):
    reader = bearer(await add_token(repo, name="reader", scopes="read"))
    async with client_for(app) as c:
        r = await c.get(f"/api/tasks/{key}", params=params, headers=reader)
    assert r.status_code == 200, r.text
    return r.json()


async def _rewrite(repo, task, *, forward=True, now=200):
    """The rewrite tool's own two statements (event, then guarded update), as --apply and --undo write them."""
    old = {k: task[k] for k in ("goal", "description", "done_when")} | {"text_from_source": 1}
    new = dict(NEW) | {"text_from_source": 0}
    frm, to = (old, new) if forward else (new, old)
    ch = {"kind": "task", "id": task["id"]}
    for sql, args in rw._stmts(ch, frm=frm, to=to, now=now, note="rewrite_text" if forward else "rewrite_text undo"):
        await repo.execute(sql, args)


async def test_a_task_that_follows_its_source_has_no_note(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post_issue(client_for, app, t)
    task = await task_of(repo, "o/r#8")
    assert "stopped_following_source" not in await _read(app, client_for, repo, task["key"])


async def post_issue(client_for, app, t):
    from tests.test_ingest import post
    r = await post(client_for, app, t, [issue()], source="github-issues")
    assert r.status_code == 200, r.text


async def test_a_rewrite_says_the_task_stops_following_and_keeps_the_source_link(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post_issue(client_for, app, t)
    task = await task_of(repo, "o/r#8")
    await _rewrite(repo, task)
    assert (await task_of(repo, "o/r#8"))["text_from_source"] == 0
    out = await _read(app, client_for, repo, task["key"])
    assert as_before(out["stopped_following_source"]) == {
        "by": "rewrite", "at": 200,
        "item": {"source": "github-issues", "external_id": "o/r#8", "title": "Cards get text", "url": URL}}
    # the rewrite's row shows in the activity by default, with the original text in its payload
    row = next(r for r in out["activity"] if r["type"] == "event" and r["kind"] == "task.updated")
    assert row["payload"]["description"]["from"] == task["description"]
    assert row["payload"]["via_script"] == "rewrite_text"


async def test_after_the_undo_the_task_follows_again_and_the_undo_row_shows(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post_issue(client_for, app, t)
    task = await task_of(repo, "o/r#8")
    await _rewrite(repo, task)
    await _rewrite(repo, task, forward=False, now=300)
    assert (await task_of(repo, "o/r#8"))["description"] == task["description"]
    out = await _read(app, client_for, repo, task["key"])
    assert "stopped_following_source" not in out
    undo = [r for r in out["activity"] if r["type"] == "event" and r["kind"] == "task.updated"]
    assert [r["payload"]["via_script"] for r in undo] == ["rewrite_text undo", "rewrite_text"]


def test_the_undo_of_a_rewrite_is_not_folded_as_a_sync_change():
    # the backfill script's own "take the source's text" row stays a sync change; the rewrite's undo is not one
    text = {"description": {"from": "a", "to": "b"}, "text_from_source": {"from": 0, "to": 1}}
    row = {"type": "event", "kind": "task.updated", "subject_type": "task", "subject_id": 1}
    assert _sync_change({**row, "payload": {**text, "via_script": "backfill_task_text"}}, {}) is True
    assert _sync_change({**row, "payload": {**text, "via_script": "rewrite_text undo"}}, {}) is False


async def test_a_person_edit_records_and_says_the_task_stops_following(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post_issue(client_for, app, t)
    task = await task_of(repo, "o/r#8")
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        r = await c.patch(f"/api/tasks/{task['key']}", json={"description": "My own words."}, headers=person)
        assert r.status_code == 200, r.text
        # a second edit of a task that already stopped following records no flip
        r = await c.patch(f"/api/tasks/{task['key']}", json={"description": "My words again."}, headers=person)
    ev = [json.loads(e["payload"]) for e in await repo.query(
        "select payload from events where kind = 'task.updated' order by id")]
    assert ev[0]["text_from_source"] == {"from": 1, "to": 0} and "text_from_source" not in ev[1]
    assert ev[0]["description"] == {"from": task["description"], "to": "My own words."}
    note = (await _read(app, client_for, repo, task["key"]))["stopped_following_source"]
    assert note["by"] == "edit" and note["item"]["url"] == URL


async def test_an_edit_of_other_fields_records_no_flip(make_app, client_for):
    app, repo, t = await app_for(make_app, client_for)
    await post_issue(client_for, app, t)
    task = await task_of(repo, "o/r#8")
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        await c.patch(f"/api/tasks/{task['key']}", json={"priority": "high"}, headers=person)
    ev = json.loads((await repo.first("select payload from events where kind = 'task.updated'"))["payload"])
    assert "text_from_source" not in ev
    assert "stopped_following_source" not in await _read(app, client_for, repo, task["key"])
