"""The epic page in the task page's design F (GitHub issue #40).

The epic read says since when the epic is stalled, which of its open tasks have had no progress for the status
page's forgotten window (so a stalled header never sits over "no task is stalled" without a reason), which task each
activity row is about, which rows are sync changes, and the epic's `last` move. None of it costs a D1 call per task.
"""
import json

from loopboard import reads
from loopboard.model import DAY
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_item, mk_task
from tests.test_reads_cost import counting_repo
from tests.test_reads_decisions import mk_decision

H = 3600


async def made(repo, task_id, at):
    await repo.execute("update tasks set created_at = ? where id = ?", (at, task_id))


async def line(repo, item_id, at, text, by="agent:coder"):
    await repo.execute("insert into progress(item_id, ref, at, by, kind, text, created_at) values(?,?,?,?,?,?,?)",
                       (item_id, f"r{at}-{item_id}", at, by, "comment", text, at))


async def event(repo, subject_type, subject_id, at, kind, payload, actor="bot"):
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                       "values(?,?,'ingest',?,?,?,?)", (at, actor, subject_type, subject_id, kind, json.dumps(payload)))


async def test_a_stalled_epic_says_since_when():
    _, repo = await counting_repo()
    e = await mk_epic(repo, last=NOW - 20 * DAY)
    await repo.execute("update epics set stalled_since = ? where id = ?", (NOW - 3 * DAY, e))
    t = await mk_task(repo, epic_id=e, last=NOW - 20 * DAY)
    await made(repo, t, NOW - 20 * DAY)
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert out["epic"]["stalled"] is True
    assert out["epic"]["stalled_since"] == NOW - 3 * DAY


async def test_an_epic_that_is_not_stalled_has_no_stalled_since():
    _, repo = await counting_repo()
    e = await mk_epic(repo)
    # a stale stored time (the cron clears it on its next pass) never shows on an epic that reads as moving
    await repo.execute("update epics set stalled_since = ? where id = ?", (NOW - 3 * DAY, e))
    t = await mk_task(repo, epic_id=e)
    await made(repo, t, NOW - H)
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert out["epic"]["stalled"] is False
    assert out["epic"]["stalled_since"] is None


async def seed_progress(repo):
    """One task per case of the status page's forgotten rule, in one open epic."""
    e = await mk_epic(repo, last=NOW - 30 * DAY)
    ids = {}
    ids["old_plain"] = await mk_task(repo, epic_id=e, summary="old plain", last=NOW - 20 * DAY)
    await made(repo, ids["old_plain"], NOW - 20 * DAY)
    ids["fresh_plain"] = await mk_task(repo, epic_id=e, summary="fresh plain", last=NOW - H)
    await made(repo, ids["fresh_plain"], NOW - 2 * DAY)
    # an edit moves only `updated_at`, never the clock (loopboard#64)
    ids["edited"] = await mk_task(repo, epic_id=e, summary="edited", last=NOW - 12 * DAY)
    await repo.execute("update tasks set updated_at = ? where id = ?", (NOW - H, ids["edited"]))
    # an answer or a status change does move it: progress, as on the stalled clock (loopboard#68)
    ids["answered"] = await mk_task(repo, epic_id=e, summary="answered", last=NOW - H)
    await made(repo, ids["answered"], NOW - 12 * DAY)
    await made(repo, ids["edited"], NOW - 12 * DAY)
    # a link that moved lately is progress; one quiet for weeks is not
    ids["moving_link"] = await mk_task(repo, epic_id=e, summary="moving link", last=NOW - 30 * DAY)
    await mk_item(repo, "k-moving", None, "in_progress", task_id=ids["moving_link"], filing="epic", last=NOW - DAY)
    ids["quiet_link"] = await mk_task(repo, epic_id=e, summary="quiet link", last=NOW - 30 * DAY)
    await mk_item(repo, "k-quiet", None, "in_progress", task_id=ids["quiet_link"], filing="epic", last=NOW - 9 * DAY)
    # a runner's line is progress; the owner's own line is not
    ids["agent_line"] = await mk_task(repo, epic_id=e, summary="agent line", last=NOW - 30 * DAY)
    i = await mk_item(repo, "k-line", None, "in_progress", task_id=ids["agent_line"], filing="epic",
                      last=NOW - 20 * DAY)
    await line(repo, i, NOW - 2 * DAY, "Halfway through the migration.")
    ids["owner_line"] = await mk_task(repo, epic_id=e, summary="owner line", last=NOW - 30 * DAY)
    i = await mk_item(repo, "k-own", None, "in_progress", task_id=ids["owner_line"], filing="epic",
                      last=NOW - 20 * DAY)
    await line(repo, i, NOW - DAY, "Any news?", by="human:owner")
    # waiting on the owner is his turn, never forgotten; nor is work that only waits for the release
    ids["on_you"] = await mk_task(repo, epic_id=e, summary="on you", waiting_on="human:owner", last=NOW - 30 * DAY)
    await repo.execute("update tasks set question = 'Go?', answer_how = 'Reply:' where id = ?", (ids["on_you"],))
    ids["release"] = await mk_task(repo, epic_id=e, summary="release", last=NOW - 30 * DAY)
    await mk_item(repo, "o/r#5", None, "review", source="github", task_id=ids["release"], filing="epic",
                  merged=NOW - 20 * DAY, last=NOW - 20 * DAY)
    ids["done"] = await mk_task(repo, epic_id=e, summary="done", status="done", confirmed=NOW - 20 * DAY,
                                last=NOW - 20 * DAY)
    return ids


async def test_open_tasks_with_no_progress_for_the_forgotten_window_are_marked():
    _, repo = await counting_repo()
    await seed_progress(repo)
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    got = {t["summary"]: t.get("no_progress_since") for t in out["tasks"]}
    assert got == {
        "old plain": NOW - 20 * DAY,
        "fresh plain": None,
        "edited": NOW - 12 * DAY,
        "answered": None,
        "moving link": None,
        "quiet link": NOW - 9 * DAY,
        "agent line": None,
        "owner line": NOW - 20 * DAY,
        "on you": None,
        "release": None,
        "done": None,
    }
    # absent rather than null, so a task with progress reads exactly as before
    assert all("no_progress_since" not in t for t in out["tasks"] if t["summary"] in ("fresh plain", "done"))


async def test_a_parked_or_closed_epic_marks_no_task():
    for manual in ("backlog", "canceled"):
        _, repo = await counting_repo()
        e = await mk_epic(repo, manual=manual, board=manual, last=NOW - 30 * DAY)
        t = await mk_task(repo, epic_id=e, last=NOW - 30 * DAY)
        await made(repo, t, NOW - 30 * DAY)
        out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
        assert [t.get("no_progress_since") for t in out["tasks"]] == [None], manual


async def test_other_reads_do_not_carry_the_mark(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed_progress(repo)
    token = await add_token(repo, scopes="read")
    async with client_for(app) as c:
        board = (await c.get("/api/projects/DEMO/tasks", headers=bearer(token))).json()
        task = (await c.get("/api/tasks/DEMO-1", headers=bearer(token))).json()
    cards = [t for lane in board["lanes"] for col in lane["tasks"].values() for t in col]
    assert cards and all("no_progress_since" not in t for t in cards)
    assert "no_progress_since" not in task


async def epic_calls(n_tasks: int) -> int:
    db, repo = await counting_repo()
    e = await mk_epic(repo)
    for n in range(n_tasks):
        t = await mk_task(repo, epic_id=e, summary=f"t{n}")
        i = await mk_item(repo, f"k{n}", None, "in_progress", task_id=t, filing="epic")
        await line(repo, i, NOW - n, f"line {n}")
        await event(repo, "task", t, NOW - n, "task.status_changed", {"status": {"from": "todo", "to": "in_progress"}})
    db.log.clear()
    await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    return len(db.log)


# D1 calls of one epic page read: 11 before issue #40, plus the epic's progress lines (one select for the activity).
EPIC_PAGE_CALLS = 12


async def test_the_epic_read_costs_one_call_more_whatever_its_size():
    assert await epic_calls(1) == await epic_calls(12) == EPIC_PAGE_CALLS


async def seed_activity(repo):
    e = await mk_epic(repo)
    a = await mk_task(repo, epic_id=e, summary="a")
    b = await mk_task(repo, epic_id=e, summary="b")
    i = await mk_item(repo, "k-a", None, "in_progress", task_id=a, filing="epic", source="kanban")
    await event(repo, "epic", e, NOW - 500, "epic.updated", {"title": {"from": "x", "to": "E"}}, actor="human:owner")
    await event(repo, "task", b, NOW - 400, "task.status_changed", {"status": {"from": "todo", "to": "in_progress"}})
    await line(repo, i, NOW - 300, "Tests pass; opening the PR next.")
    # a runner's status flip is a sync change: listed for readers that want it, never the epic's last move
    await event(repo, "item", i, NOW - 200, "item.updated", {"raw_status": {"from": "a", "to": "b"}})
    await mk_decision(repo, "D-4", task_id=b, status="answered", answer="Ship it", at=NOW - 250)
    return e, a, b, i


async def test_activity_rows_name_their_task_and_fold_marks_sync_changes():
    _, repo = await counting_repo()
    await seed_activity(repo)
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    rows = [(r["type"], r.get("kind") or r.get("status"), r.get("task_key"), r.get("sync", False))
            for r in out["activity"]]
    assert rows == [
        ("event", "item.updated", "DEMO-1", True),
        ("decision", "answered", "DEMO-2", False),
        ("progress", "comment", "DEMO-1", False),
        ("event", "task.status_changed", "DEMO-2", False),
        ("event", "epic.updated", None, False),
    ]
    # an item's row and a runner's line carry the item, as the task page's rows do
    prog = next(r for r in out["activity"] if r["type"] == "progress")
    assert prog["item"]["source"] == "kanban" and prog["item"]["external_id"] == "k-a"


async def test_the_epic_last_move_is_the_newest_row_that_says_where_the_work_stands():
    _, repo = await counting_repo()
    await seed_activity(repo)
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert out["last"]["type"] == "decision" and out["last"]["reply_code"] == "D-4"
    assert out["last"]["task_key"] == "DEMO-2"


async def test_an_epic_with_no_counting_row_has_no_last():
    _, repo = await counting_repo()
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e)
    await event(repo, "epic", e, NOW - 5, "epic.updated", {"title": {"from": "x", "to": "E"}})
    out = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert out["last"] is None
