"""Untouched tasks (loopboard#64): a task nobody has taken reads Not started with no owner, and only real work moves
the stalled clock."""
import json

import pytest

from loopboard import reads
from loopboard.derive import moved_at, not_taken
from tests.test_auth import add_token, bearer
from tests.test_ingest import item
from tests.test_reads import H, NOW, mk_epic, mk_item, mk_task
from tests.test_reads_decisions import mk_decision

DAY = 24 * H
TRIAGE = "agent:triager"


async def mk_issue(repo, ext="acme/app#1", *, epic=None, task=None, waiting_on=TRIAGE, owner="github-issues",
                   last=NOW - 30 * DAY, cat="backlog", task_last=None, task_waits=TRIAGE):
    """A GitHub issue filed as a task the way ingest files one; returns the task's key."""
    task = task or await mk_task(repo, epic_id=epic, waiting_on=task_waits, owner=owner,
                                 last=task_last if task_last is not None else last)
    await mk_item(repo, ext, epic, cat, source="github-issues", waiting_on=waiting_on, last=last, task_id=task)
    return (await repo.first("select key from tasks where id = ?", (task,)))["key"]


async def view(repo, key, now=NOW):
    return await reads.task_detail(repo, key=key, now=now)


async def clock(repo, key):
    return (await repo.first("select last_activity_at from tasks where key = ?", (key,)))["last_activity_at"]


# --- 1. nobody has taken it ---

async def test_untriaged_issue_nobody_took_is_not_started(repo):
    key = await mk_issue(repo)
    v = await view(repo, key)
    assert (v["status"], v["not_started"], v["owner"], v["waiting_on"]) == ("todo", True, None, None)
    assert [x["waiting_on"] for x in v["links"]] == [None]
    # what is stored stays: a nudge still knows which agent would open the card
    assert (await repo.first("select waiting_on from tasks where key = ?", (key,)))["waiting_on"] == TRIAGE


async def test_not_started_is_not_counted_as_waiting_on_an_agent(repo):
    key = await mk_issue(repo, epic=await mk_epic(repo, waiting_on="human:owner", last=NOW - 30 * DAY))
    await repo.execute("update tasks set goal = 'g'")
    assert [r for r in await reads.stalled(repo, now=NOW, waiting_on="agent")] == []
    assert [r for r in await reads.stalled(repo, now=NOW, waiting_on="source")] == []
    rows = {r["ref"]: r for r in await reads.stalled(repo, now=NOW)}
    assert (rows[key]["waiting_group"], rows[key]["waiting_on"]) == ("nobody", None)
    # its epic, whose next step it is, waits on nobody either
    assert rows["DEMO-E1"]["waiting_group"] == "nobody"


@pytest.mark.parametrize("how", ["assigned", "owner named", "handed to someone", "a run", "a finished run", "a question"])
async def test_a_task_someone_took_keeps_its_owner(repo, how):
    if how == "assigned":  # the connector sends an assigned issue as todo, waiting on the assignee
        key = await mk_issue(repo, cat="todo", waiting_on="agent:builder", task_waits="agent:builder")
    elif how == "owner named":
        key = await mk_issue(repo, owner="builder")
    elif how == "handed to someone":
        key = await mk_issue(repo, task_waits="agent:builder")
    else:
        key = await mk_issue(repo)
        t = await repo.first("select id from tasks where key = ?", (key,))
        if how == "a question":
            await repo.execute("update tasks set question = 'Which?', waiting_on = 'human:owner'")
        else:
            await mk_item(repo, "bot#1", None, "in_progress" if how == "a run" else "done", source="orca", task_id=t["id"])
    v = await view(repo, key)
    assert "not_started" not in v and v["owner"] and v["waiting_on"]


async def test_a_canceled_run_or_a_closed_question_is_not_taking_it(repo):
    key = await mk_issue(repo)
    t = await repo.first("select id from tasks where key = ?", (key,))
    await mk_item(repo, "bot#1", None, "canceled", source="orca", task_id=t["id"])
    await mk_item(repo, "D-1", None, "done", source="hermes-asks", task_id=t["id"], waiting_on=None)
    assert (await view(repo, key))["not_started"] is True


async def test_a_task_without_an_issue_is_never_not_started(repo):
    t = await mk_task(repo, waiting_on=TRIAGE)
    key = (await repo.first("select key from tasks where id = ?", (t,)))["key"]
    v = await view(repo, key)
    assert "not_started" not in v and v["waiting_on"] == TRIAGE


async def test_an_untriaged_issue_waits_on_nobody_in_unfiled(repo):
    await mk_item(repo, "acme/app#9", cat="backlog", source="github-issues", waiting_on=TRIAGE)
    assert [r["waiting_on"] for r in await reads.unfiled(repo, now=NOW)] == [None]


async def test_the_stalled_list_marks_issues_nobody_started(repo):
    """The screen folds these: an untriaged issue and a triaged one with no assignee, never work or his own turn."""
    e = await mk_epic(repo, last=NOW - 30 * DAY)
    untriaged = await mk_issue(repo, "acme/app#1", epic=e)
    ready = await mk_issue(repo, "acme/app#2", epic=e, cat="todo", waiting_on="source:github", task_waits="source:github")
    assigned = await mk_issue(repo, "acme/app#3", epic=e, cat="todo", waiting_on="agent:b", task_waits="agent:b")
    await repo.execute("update items set owner = 'agent:b' where external_id = 'acme/app#3'")
    his = await mk_issue(repo, "acme/app#4", epic=e, cat="todo", waiting_on="human:o", task_waits="human:o")
    planned = await key_of(repo, await mk_task(repo, epic_id=e, last=NOW - 30 * DAY))
    await repo.execute("update tasks set goal = 'g'")
    rows = {r["ref"]: r.get("untouched", False) for r in await reads.stalled(repo, now=NOW) if r["kind"] == "task"}
    assert rows == {untriaged: True, ready: True, assigned: False, his: False, planned: False}


def test_not_taken_reads_the_default_whoever_it_names():
    issue = {"source": "github-issues", "status_category": "backlog", "waiting_on": "human:owner"}
    task = {"status": "todo", "owner": "github-issues", "waiting_on": "human:owner"}
    assert not_taken(task, [issue])
    assert not not_taken({**task, "status": "canceled"}, [issue])
    assert not not_taken(task, [])


# --- 2. the stalled clock ---

class Api:
    """The app on the test's own database, called at a chosen time as the owner (a human write token)."""
    def __init__(self, app, repo, client_for, clock, tokens):
        self.app, self.repo, self.client_for, self.clock, self.tokens = app, repo, client_for, clock, tokens

    async def __call__(self, method, path, body, *, ok=200, by="human", at=NOW):
        self.clock["now"] = at
        async with self.client_for(self.app) as c:
            r = await c.request(method, path, json=body, headers=bearer(self.tokens[by]))
        assert r.status_code == ok, r.text
        return r.json()

    async def patch(self, key, body):
        return await self("PATCH", f"/api/tasks/{key}", body)


@pytest.fixture
async def api(make_app, client_for):
    clock = {"now": NOW}
    app, repo = make_app(clock=lambda: clock["now"], answer_enabled=True)
    tokens = {"human": await add_token(repo, name="owner", scopes="read,write,human"),
              "runner": await add_token(repo, name="r", scopes="runner:orca"),
              "sync": await add_token(repo, name="s", scopes="ingest", source="github-issues"),
              "relay": await add_token(repo, name="relay", scopes="answer:relay")}
    return Api(app, repo, client_for, clock, tokens)


async def key_of(repo, task_id):
    return (await repo.first("select key from tasks where id = ?", (task_id,)))["key"]


@pytest.mark.parametrize("body", [
    {"summary": "Clearer words"}, {"goal": "One plain goal"}, {"description": "Longer"}, {"done_when": "- It works"},
    {"labels": ["x"]}, {"type": "bug"}, {"change_type": "bug"}, {"priority": "high"}, {"refs": ["OLD-1"]},
    {"epic_key": "DEMO-E1"}, {"waiting_on": "agent:helper"}, {"owner": "helper"}])
async def test_a_board_edit_does_not_reset_the_clock(api, body):
    repo = api.repo
    await mk_epic(repo)
    key = await mk_issue(repo, last=NOW - 30 * DAY)
    await api.patch(key, body)
    assert await clock(repo, key) == NOW - 30 * DAY
    assert (await view(repo, key))["stalled"] is True
    assert (await repo.first("select updated_at from tasks where key = ?", (key,)))["updated_at"] == NOW


async def test_filing_an_old_issue_does_not_make_it_fresh(api):
    repo, old = api.repo, NOW - 30 * DAY
    e = await mk_epic(repo, last=old)
    i = await mk_item(repo, "acme/app#1", cat="backlog", source="github-issues", waiting_on=TRIAGE, last=old)
    await repo.execute("update items set project_id = 1")
    await api("POST", f"/api/items/{i}/filing", {"filing": "epic", "epic_key": "DEMO-E1"})
    v = await view(repo, (await repo.first("select key from tasks"))["key"])
    assert v["stalled"] is True and v["last_activity_at"] == old and v["not_started"] is True
    assert (await repo.first("select last_activity_at as a from epics where id = ?", (e,)))["a"] == old


def test_planned_work_with_no_link_counts_from_its_creation():
    assert moved_at({"last_activity_at": 5, "created_at": 5}, []) == 5
    issue = {"last_activity_at": 3}
    assert moved_at({"last_activity_at": 5, "created_at": 5}, [issue]) == 3  # only filed at 5
    assert moved_at({"last_activity_at": 9, "created_at": 5}, [issue]) == 9  # moved since


async def test_source_activity_resets_the_clock(api):
    key = await mk_issue(api.repo, last=NOW - 30 * DAY)
    at = "2027-01-15T07:00:00Z"
    await api("POST", "/api/ingest", {"source": "github-issues", "items": [
        item(external_id="acme/app#1", status_category="backlog", waiting_on=TRIAGE, last_activity_at=at)]}, by="sync")
    assert (await view(api.repo, key))["stalled"] is False


async def test_a_question_and_a_persons_status_change_reset_the_clock(api):
    for method, path, body in (("PATCH", "", {"question": "Which one?", "answer_how": "Reply here"}),
                               ("POST", "/status", {"status": "in_progress"})):
        key = await key_of(api.repo, await mk_task(api.repo, last=NOW - 30 * DAY))
        await api(method, f"/api/tasks/{key}{path}", body)
        assert await clock(api.repo, key) == NOW


async def test_a_note_to_the_agent_and_its_reply_reset_the_clock(api):
    repo = api.repo
    t = await mk_task(repo, last=NOW - 30 * DAY)
    key = await key_of(repo, t)
    await mk_item(repo, "bot#1", None, "in_progress", source="orca", task_id=t, last=NOW - 30 * DAY)
    m = await api("POST", f"/api/tasks/{key}/messages", {"kind": "send_back", "text": "Not yet"}, ok=201)
    assert await clock(repo, key) == NOW
    ack = f"/api/runners/orca/messages/{m['id']}/ack"
    await api("POST", ack, {"state": "delivered", "evidence": "sent"}, by="runner", at=NOW + 60)
    assert await clock(repo, key) == NOW  # delivery is transport, not work
    await api("POST", ack, {"state": "acted", "evidence": "done"}, by="runner", at=NOW + 90)
    assert await clock(repo, key) == NOW + 90
    await api("POST", ack, {"state": "acted", "evidence": "again"}, by="runner", at=NOW + 500)
    assert await clock(repo, key) == NOW + 90  # a repeated ack changes nothing


async def test_an_answer_resets_the_clock_of_the_task_it_is_about(api):
    repo = api.repo
    await mk_epic(repo)
    t = await mk_task(repo, last=NOW - 30 * DAY)
    await mk_decision(repo, "D-1", task_id=t)
    await api("POST", "/api/decisions/D-1/answer", {"text": "yes", "answered_by": "human:owner"}, by="relay")
    assert await clock(repo, await key_of(repo, t)) == NOW


async def test_a_booked_wait_never_stalls_and_an_overdue_one_does(repo):
    t = await mk_task(repo, last=NOW - 60 * DAY)
    i = await mk_item(repo, "bot#1", None, "in_progress", source="orca", task_id=t, waiting_on="source:orca",
                      last=NOW - 60 * DAY)
    await repo.execute("update items set wait_known = 1, wait_until = ? where id = ?", (NOW + DAY, i))
    key = await key_of(repo, t)
    assert (await view(repo, key))["stalled"] is False
    await repo.execute("update items set wait_until = ? where id = ?", (NOW - DAY, i))
    assert (await view(repo, key))["stalled"] is True


async def test_a_parked_epic_never_stalls_and_taking_it_up_restarts_the_clock(api):
    repo = api.repo
    e = await mk_epic(repo, manual="backlog", board="backlog", waiting_on="agent:a")
    parked = await mk_issue(repo, "acme/app#7", epic=e, last=NOW - 60 * DAY)
    assert (await view(repo, parked))["stalled"] is False
    await api("PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert await clock(repo, parked) == NOW and (await view(repo, parked))["stalled"] is False


async def test_setting_a_started_epic_to_todo_keeps_the_clocks(api):
    """Issue #69: Backlog is only its hand-set column while a running task shows it In progress. Nothing was parked, so
    its stalled tasks stay stalled, and so does the epic's own clock."""
    repo = api.repo
    e = await mk_epic(repo, manual="backlog", board="in_progress", last=NOW - 30 * DAY, waiting_on="agent:a")
    await mk_task(repo, epic_id=e, status="in_progress", last=NOW)
    idle = await key_of(repo, await mk_task(repo, epic_id=e, last=NOW - 60 * DAY))
    assert (await view(repo, idle))["stalled"] is True
    await api("PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    row = await repo.first("select manual_column, board_column, last_activity_at from epics")
    assert tuple(row.values()) == ("todo", "in_progress", NOW - 30 * DAY)
    assert await clock(repo, idle) == NOW - 60 * DAY and (await view(repo, idle))["stalled"] is True


async def test_an_epic_edit_does_not_reset_the_epics_clock(api):
    repo, sql = api.repo, "select last_activity_at as a from epics"
    await mk_epic(repo, last=NOW - 30 * DAY, waiting_on="agent:a")
    for body in ({"title": "New"}, {"goal": "New goal"}, {"next_step": "x"}, {"change_type": "bug"}):
        await api("PATCH", "/api/epics/DEMO-E1", body)
        assert (await repo.first(sql))["a"] == NOW - 30 * DAY
    await api("PATCH", "/api/epics/DEMO-E1", {"manual_column": "backlog"})
    assert (await repo.first(sql))["a"] == NOW


# --- the backfill (0027) ---

async def test_0027_sets_the_clock_from_the_real_events():
    from tests.fakes.d1 import FakeD1
    from loopboard.db import Repo
    db = FakeD1()
    db.apply_migrations(upto="0025_task_reply_code_index.sql")
    repo = Repo(db)
    e = await mk_epic(repo, last=NOW)
    edited, moved, asked, noted, answered, done = [await mk_task(repo, epic_id=e, last=NOW) for _ in range(6)]
    await repo.execute("update tasks set created_at = ?", (NOW - 40 * DAY,))
    await repo.execute("update epics set created_at = ?", (NOW - 50 * DAY,))
    await repo.execute("update tasks set status = 'done' where id = ?", (done,))

    async def ev(tid, kind, days, payload=None, via="api", stype="task"):
        await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
                           "values (?, 'x', ?, ?, ?, ?, ?)", (NOW - days * DAY, via, stype, tid, kind, json.dumps(payload or {})))
    await ev(edited, "task.updated", 1, {"goal": {"from": None, "to": "g"}})
    await ev(edited, "task.status_changed", 2, via="migration")
    await ev(moved, "task.status_changed", 20)
    await ev(moved, "task.updated", 1, {"epic_key": {"from": None, "to": "DEMO-E1"}})
    await ev(asked, "task.updated", 10, {"question": {"from": None, "to": "Which?"}})
    await ev(noted, "task.message_queued", 9)
    await mk_decision(repo, "D-1", task_id=answered)
    await repo.execute("update decisions set answered_at = ?", (NOW - 8 * DAY,))
    # leaving Backlog restarted the clock of the epic's tasks: that stays
    e2 = await mk_epic(repo, "DEMO-E2", last=NOW)
    unparked = await mk_task(repo, epic_id=e2, last=NOW)
    await repo.execute("update tasks set created_at = 1 where id = ?", (unparked,))
    await ev(e2, "epic.updated", 3, {"manual_column": "todo"}, stype="epic")
    db.apply_migrations()
    got = {r["id"]: (NOW - r["last_activity_at"]) // DAY for r in await repo.query("select id, last_activity_at from tasks")}
    assert got == {edited: 40, moved: 20, asked: 10, noted: 9, answered: 8, done: 0, unparked: 3}
    epics = {r["id"]: (NOW - r["last_activity_at"]) // DAY for r in await repo.query("select id, last_activity_at from epics")}
    assert epics == {e: 20, e2: 3}  # the status change of its task; its own column change
