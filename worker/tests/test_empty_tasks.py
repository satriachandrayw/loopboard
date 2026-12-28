"""A task the board made is canceled when its last work is filed elsewhere, with a note that says where it went (#96)."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from loopboard import reads, writes
from loopboard.model import FilingIn, TaskIn, TaskPatch
from tests.test_ingest import T2, item, mk_epic, post, row
from tests.test_ingest_own_task import orca, orca_app, task_of
from tests.test_reads import mk_task

NOW = 1_800_000_000
BY = dict(actor="human:o", now=NOW)


async def status(repo, key):
    return (await repo.first("select status from tasks where key = ?", (key,)))["status"]


async def notes(repo, key):
    return [json.loads(r["payload"]) for r in await repo.query(
        "select e.payload from events e join tasks t on t.id = e.subject_id where e.subject_type = 'task' and t.key = ? "
        "and e.kind = 'task.status_changed' order by e.id", (key,))]


async def world(make_app, client_for, **over):
    """helper#1 on DEMO-1, the task the board made for it; DEMO-2 is a planned one in DEMO-E1."""
    app, repo, t = await orca_app(make_app, client_for)
    assert (await post(client_for, app, t, [orca(**over)], source="orca")).json()["own_tasks"] == 1
    await writes.create_task(repo, project_key="DEMO", actor="human:o", now=NOW, body=TaskIn(
        summary="Planned", description="Words.", done_when="It is there.", owner="agent:a", waiting_on="agent:a", epic_key="DEMO-E1"))
    return app, repo, t, (await row(repo, "helper#1"))["id"]


async def file(repo, iid, how, to=None):
    if how == "link":
        return await writes.link_item(repo, item_id=iid, task_key=to, **BY)
    if how == "unlink":
        return await writes.unlink_item(repo, item_id=iid, **BY)
    if how == "task":
        return await writes.create_task(repo, project_key="DEMO", **BY, body=TaskIn(
            summary="Mine", description="Words.", done_when="It is there.", owner="agent:a", waiting_on="agent:a", item_id=iid))
    return await writes.set_filing(repo, item_id=iid, body=FilingIn(filing=how, **(to or {})), **BY)


@pytest.mark.parametrize("how,to,note", [
    ("link", "DEMO-2", "its only work went to DEMO-2"),
    ("epic", {"epic_key": "SITE-E1"}, "its only work went to SITE-1"),
    ("standalone", {"project_key": "SITE"}, "its only work went to SITE-1"),
    ("task", None, "its only work went to DEMO-3"),
    ("ignored", None, "its only work was ignored"),
    ("unlink", None, "its only work went back to Unfiled"),
])
async def test_filing_the_last_work_elsewhere_cancels_the_task_with_a_note(make_app, client_for, how, to, note):
    app, repo, t, iid = await world(make_app, client_for)
    await mk_epic(repo, "SITE-E1", "SITE")
    clock = (await repo.first("select last_activity_at from tasks where key = 'DEMO-1'"))["last_activity_at"]
    await file(repo, iid, how, to)
    assert await status(repo, "DEMO-1") == "canceled"
    assert await notes(repo, "DEMO-1") == [{"from": "todo", "to": "canceled", "reason": note, "item": "orca:helper#1"}]
    page = await reads.task_detail(repo, key="DEMO-1", now=NOW, activity_limit=50)
    assert page["status"] == "canceled" and any((r.get("payload") or {}).get("reason") == note for r in page["activity"])
    # Filing is no work, so it moves no clock.
    assert (await repo.first("select last_activity_at from tasks where key = 'DEMO-1'"))["last_activity_at"] == clock
    assert await status(repo, "DEMO-2") == "todo"


async def test_a_task_that_only_changed_epic_is_still_the_boards_own(make_app, client_for):
    app, repo, t, iid = await world(make_app, client_for)
    await file(repo, iid, "epic", {"epic_key": "DEMO-E1"})
    assert (await task_of(repo, "helper#1"))["key"] == "DEMO-1" and await notes(repo, "DEMO-1") == []
    await file(repo, iid, "link", "DEMO-2")
    assert await status(repo, "DEMO-1") == "canceled"


async def _more_work(repo, tid):
    pid = (await repo.first("select project_id from tasks where id = ?", (tid,)))["project_id"]
    await repo.execute("insert into items(source, external_id, project_id, filing, title, status_category, task_id, last_activity_at, "
                       "created_at, updated_at) values ('kanban', 't_1', ?, 'standalone', 'Card', 'todo', ?, 1, 1, 1)", (pid, tid))


async def _edit(repo, tid):
    await writes.patch_task(repo, key="DEMO-1", changes=TaskPatch(summary="My own words"), **BY)


async def _question(repo, tid):
    await repo.execute("insert into decisions(reply_code, task_id, question, options, status, source, external_id, seq, created_at, "
                       "updated_at, status_at) values ('D-1', ?, 'Which?', '[]', 'open', 'hermes-asks', 'D-1', 1, 1, 1, 1)", (tid,))


async def _own_question(repo, tid):
    await repo.execute("update tasks set question = 'Which?', answer_how = 'Reply' where id = ?", (tid,))


async def _message(repo, tid):
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) "
                       "values ('orca', 'comment', ?, 'orca:helper#1', 'Hello', 'human:o', 1)", (tid,))


async def _doc(repo, tid):
    await repo.execute("insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
                       "values ('task', ?, 'note', 'a.md', 'A', 'design', 'x', 1)", (tid,))


async def _relation(repo, tid):
    other = await repo.first("select id from tasks where key = 'DEMO-2'")
    await repo.execute("insert into relations(kind, from_type, from_id, to_type, to_id, created_at) values ('blocks', 'task', ?, 'task', ?, 1)",
                       (other["id"], tid))


@pytest.mark.parametrize("holds", [_more_work, _edit, _question, _own_question, _message, _doc, _relation], ids=lambda f: f.__name__[1:])
@pytest.mark.parametrize("how,to", [("link", "DEMO-2"), ("ignored", None)])
async def test_a_task_with_anything_else_on_it_stays_open(make_app, client_for, holds, how, to):
    app, repo, t, iid = await world(make_app, client_for)
    await holds(repo, (await task_of(repo, "helper#1"))["id"])
    await file(repo, iid, how, to)
    assert await status(repo, "DEMO-1") == "todo" and await notes(repo, "DEMO-1") == []


async def test_a_task_a_person_made_stays_open(make_app, client_for):
    app, repo, t, iid = await world(make_app, client_for)
    await file(repo, iid, "link", "DEMO-2")
    await file(repo, iid, "ignored")
    assert await status(repo, "DEMO-2") == "todo"


@pytest.mark.parametrize("away,back", [("ignored", "standalone"), ("ignored", "epic"), ("unlink", "sync"), ("link", "sync")])
async def test_filing_it_back_leaves_one_open_task_for_it(make_app, client_for, away, back):
    app, repo, t, iid = await world(make_app, client_for)
    await file(repo, iid, away, "DEMO-2" if away == "link" else None)
    if back == "sync":
        if away == "link":
            await file(repo, iid, "unlink")
        await post(client_for, app, t, [orca(last_activity_at=T2)], source="orca")
    else:
        await file(repo, iid, back, {"epic_key": "DEMO-E1"} if back == "epic" else {"project_key": "DEMO"})
    mine = await repo.query("select key, status from tasks where origin_item_id = ? order by id", (iid,))
    assert [m["status"] for m in mine] == ["canceled", "todo"]
    assert (await task_of(repo, "helper#1"))["key"] == mine[1]["key"]


async def test_the_task_of_a_second_record_of_one_item_is_canceled(make_app, client_for):
    """An item that changed bot and was on the board under both ids, each on a task (#90)."""
    app, repo, t, iid = await world(make_app, client_for)
    await post(client_for, app, t, [orca("second#1")], source="orca")
    spare = await task_of(repo, "second#1")
    await post(client_for, app, t, [orca("second#1", former_ids=["helper#1"], last_activity_at=T2)], source="orca")
    assert (await task_of(repo, "second#1"))["key"] == "DEMO-1" and await status(repo, "DEMO-1") == "todo"
    assert await status(repo, spare["key"]) == "canceled"
    assert (await notes(repo, spare["key"]))[0]["reason"] == "its only work went to DEMO-1"


async def test_a_follow_up_that_moves_on_leaves_no_empty_task(make_app, client_for):
    app, repo, t, iid = await world(make_app, client_for)
    await repo.execute("update items set source = 'hermes-threads' where id = ?", (iid,))
    from tests.test_auth import add_token
    h = await add_token(repo, name="threads", scopes="ingest", source="hermes-threads")
    r = await post(client_for, app, h, [item(external_id="helper#1", project_key="DEMO", follow_up=True, task_key="DEMO-2", last_activity_at=T2)],
                   source="hermes-threads")
    assert r.json()["follow_ups_placed"] == 1
    assert await status(repo, "DEMO-1") == "canceled"


# --- the script for the ones left behind before this rule ---

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cancel_empty_tasks.py"


async def test_the_script_cancels_the_ones_left_behind_and_can_undo_it(make_app, client_for, tmp_path):
    app, repo, t, iid = await world(make_app, client_for)
    pid = (await repo.first("select id from projects where key = 'DEMO'"))["id"]
    await mk_task(repo, project_id=pid)  # a planned one without work is none of its business
    two = (await repo.first("select id from tasks where key = 'DEMO-2'"))["id"]
    await repo.execute("update items set task_id = ? where id = ?", (two, iid))  # as filing left it before
    copy = sqlite3.connect(tmp_path / "copy.db")
    repo.db._conn.backup(copy)

    def run(*args):
        r = subprocess.run([sys.executable, str(SCRIPT), "--sqlite", str(tmp_path / "copy.db"), "--out", str(tmp_path), *args],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def canceled():
        return [r[0] for r in copy.execute("select key from tasks where status = 'canceled'")]
    code, out = run()
    assert code == 0 and "Empty tasks: 1" in out and "its only work went to DEMO-2" in out and canceled() == []
    code, out = run("--apply", "--expect", "2")
    assert code == 1 and "nothing written" in out and canceled() == []
    code, out = run("--apply", "--expect", "1")
    assert code == 0 and "canceled: 1" in out and canceled() == ["DEMO-1"]
    assert "Empty tasks: 0" in run()[1]
    assert "opened again: 1" in run("--undo", str(next(tmp_path.glob("empty-undo-*.json"))))[1] and canceled() == []
