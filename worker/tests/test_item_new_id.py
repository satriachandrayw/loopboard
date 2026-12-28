"""A record that got another id at its source, such as an item handed to another bot (GitHub issue #90): one live record
on its task, with everything it had, and the task ends when the item does."""
import json

import pytest

from loopboard import reads
from tests.test_ingest import T2, line, post, row
from tests.test_ingest_own_task import orca, orca_app, task_of

NOW = 1_800_000_000
T0 = "2026-11-12T08:00:00+07:00"
T3 = "2026-11-12T11:00:00+07:00"


def moved(ext="second#1", former="helper#1", **over):
    return orca(ext, former_ids=[former], last_activity_at=T2, **over)


async def live(repo):
    return [r["external_id"] for r in await repo.query(
        "select external_id from items where task_id is not null and status_category not in ('done', 'canceled') order by id")]


async def lines(repo, ext):
    return [r["ref"] for r in await repo.query(
        "select p.ref from progress p join items i on i.id = p.item_id where i.external_id = ? order by p.at, p.id", (ext,))]


async def test_a_moved_item_stays_the_same_record_and_ends_its_task(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca("helper#1/ctx_a", own_task=None), orca(progress=[line("e1")],
                                                                                claims=["orca:helper#1/ctx_a"])], source="orca")
    was, task = await row(repo, "helper#1"), await task_of(repo, "helper#1")
    r = await post(client_for, app, t, [
        orca("second#1/ctx_a", own_task=None, former_ids=["helper#1/ctx_a"]),
        moved(progress=[line("e2", "Second."), line("e1")], claims=["orca:second#1/ctx_a"])], source="orca")
    assert r.status_code == 200, r.text
    assert (r.json()["records_moved"], r.json()["created"], r.json()["own_tasks"]) == (2, 0, 0)
    now = await row(repo, "second#1")
    assert (now["id"], now["task_id"]) == (was["id"], task["id"]) and await row(repo, "helper#1") is None
    assert await lines(repo, "second#1") == ["e1", "e2"] and await live(repo) == ["second#1/ctx_a", "second#1"]

    done = dict(status_category="done", waiting_on=None, last_activity_at=T3)
    await post(client_for, app, t, [orca("second#1/ctx_a", own_task=None, former_ids=["helper#1/ctx_a"], **done),
                                    orca("second#1", former_ids=["helper#1"], **done)], source="orca")
    out = await reads.task_detail(repo, key=task["key"], now=NOW, activity_limit=50)
    assert out["status"] == "done"
    assert (await repo.first("select count(*) n from items"))["n"] == 2


async def test_two_records_of_one_item_are_settled(make_app, client_for):
    """What the board has from before: both ids, open, on one task."""
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca(progress=[line("e2"), line("e1")])], source="orca")
    task = await task_of(repo, "helper#1")
    await post(client_for, app, t, [orca("second#1", task_key=task["key"], progress=[line("e3"), line("e2")],
                                         last_activity_at=T2)], source="orca")
    assert await live(repo) == ["helper#1", "second#1"]
    first = (await row(repo, "helper#1"))["id"]
    r = await post(client_for, app, t, [moved()], source="orca")
    assert r.json()["records_moved"] == 1
    assert (await row(repo, "second#1"))["id"] == first and await live(repo) == ["second#1"]
    assert await lines(repo, "second#1") == ["e1", "e2", "e3"]
    spare = await row(repo, "helper#1")
    assert (spare["status_category"], spare["raw_status"], spare["task_id"], spare["filing"]) == ("canceled", "moved", None, "ignored")
    assert (await task_of(repo, "second#1"))["origin_item_id"] == first
    # Settled once: the same payload again changes nothing.
    n = (await repo.first("select count(*) n from events"))["n"]
    r = await post(client_for, app, t, [moved()], source="orca")
    assert r.json()["records_moved"] == 0 and (await repo.first("select count(*) n from events"))["n"] == n


async def test_an_item_that_comes_back_is_the_same_record_again(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca()], source="orca")
    task = await task_of(repo, "helper#1")
    await post(client_for, app, t, [orca("second#1", task_key=task["key"], last_activity_at=T2)], source="orca")
    await post(client_for, app, t, [moved()], source="orca")
    keep = (await row(repo, "second#1"))["id"]
    r = await post(client_for, app, t, [orca("helper#1", former_ids=["second#1"], last_activity_at=T3)], source="orca")
    assert r.status_code == 200, r.text
    assert (await row(repo, "helper#1"))["id"] == keep and await live(repo) == ["helper#1"]


async def test_the_record_with_the_task_stays(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca(project_key=None)], source="orca")
    await post(client_for, app, t, [orca("second#1", last_activity_at=T2)], source="orca")
    filed = await row(repo, "second#1")
    await post(client_for, app, t, [moved()], source="orca")
    now = await row(repo, "second#1")
    assert (now["id"], now["task_id"]) == (filed["id"], filed["task_id"])
    assert (await row(repo, "helper#1"))["raw_status"] == "moved"


async def test_an_older_message_takes_nothing_over(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca(last_activity_at=T2)], source="orca")
    r = await post(client_for, app, t, [orca("second#1", former_ids=["helper#1"], last_activity_at=T0, project_key=None)], source="orca")
    assert r.json()["records_moved"] == 0
    assert (await row(repo, "helper#1"))["raw_status"] is None


async def test_a_record_that_is_only_missing_stays_as_it_is(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca()], source="orca")
    before = await row(repo, "helper#1")
    await post(client_for, app, t, [orca("second#2", former_ids=["helper#2"])], source="orca")
    assert await row(repo, "helper#1") == before


async def test_another_source_with_the_same_id_is_never_taken(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca()], source="orca")
    await repo.execute("update items set source = 'kanban'")
    r = await post(client_for, app, t, [moved()], source="orca")
    assert (r.json()["records_moved"], r.json()["created"]) == (0, 1)


@pytest.mark.parametrize("delivered,goes_to", [(None, "orca:second#1"), (5, "orca:helper#1")])
async def test_questions_and_waiting_messages_follow_the_item(make_app, client_for, delivered, goes_to):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca()], source="orca")
    tid = (await task_of(repo, "helper#1"))["id"]
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, created_by, created_at, delivered_at) "
                       "values ('orca', 'comment', ?, 'orca:helper#1', 'x', 1, ?)", (tid, delivered))
    await post(client_for, app, t, [moved()], source="orca")
    assert (await repo.first("select target from runner_messages"))["target"] == goes_to


async def test_the_answer_names_the_items_that_have_a_task(make_app, client_for):
    """How a connector learns of an item a person filed by hand (GitHub issue #89)."""
    app, repo, t = await orca_app(make_app, client_for)
    batch = [orca(), orca("helper#2", project_key=None), orca("helper#3", project_key=None), orca("helper#1/ctx_a", own_task=None)]
    assert (await post(client_for, app, t, batch, source="orca")).json()["on_task"] == ["helper#1"]
    task = await task_of(repo, "helper#1")
    await repo.execute("update items set project_id = 1, task_id = ?, filing = 'standalone' where external_id = 'helper#2'", (task["id"],))
    await repo.execute("update items set project_id = 1, task_id = ?, filing = 'ignored' where external_id = 'helper#3'", (task["id"],))
    assert (await post(client_for, app, t, batch, source="orca")).json()["on_task"] == ["helper#1", "helper#2"]
    for none in ([orca("helper#1/ctx_a", own_task=None)], []):  # with no items: how a connector asks a Worker what it knows
        assert (await post(client_for, app, t, none, source="orca")).json()["on_task"] == []


async def test_two_lines_of_one_second_keep_their_order(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca(progress=[line("e2", "Second."), line("e1", "First.")])], source="orca")
    assert await lines(repo, "helper#1") == ["e1", "e2"]
    key = (await task_of(repo, "helper#1"))["key"]
    out = await reads.task_detail(repo, key=key, now=NOW, activity_limit=50)
    assert [r["ref"] for r in out["activity"] if r["type"] == "progress"] == ["e2", "e1"]


async def test_the_move_is_a_sync_change_in_the_activity(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca()], source="orca")
    await post(client_for, app, t, [moved()], source="orca")
    (e,) = await repo.query("select payload from events where kind = 'item.updated' and payload like '%\"record\"%'")
    assert json.loads(e["payload"]) == {"record": {"from": "helper#1", "to": "second#1"}}
