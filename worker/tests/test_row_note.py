"""A note in flight on the epic page and the tasks board (GitHub issue #37).

An owner's nudge (`comment`) the agent has not acted on yet shows on the task's row: queued for the runner, or
delivered and when. The epic read and the tasks board carry it as the task view's `note`, read as a column of the
tasks select, so neither read costs one more D1 call. Without a note in flight, the view has no `note` key.
"""
from loopboard import reads
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_task
from tests.test_reads_cost import counting_repo


async def note(repo, task_id, *, kind="comment", created=NOW - 600, delivered=None, acted=None, runner="hermes"):
    return await repo.execute(
        "insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at, delivered_at, "
        "acted_at) values (?, ?, ?, 'task:x', 'Carry on.', 'human:o', ?, ?, ?)",
        (runner, kind, task_id, created, delivered, acted))


async def seed(repo):
    e = await mk_epic(repo, waiting_on="agent:coder")
    ids = {name: await mk_task(repo, epic_id=e, summary=name, waiting_on="agent:coder")
           for name in ("plain", "queued", "delivered", "acted", "send_back", "two", "done")}
    await note(repo, ids["queued"])
    await note(repo, ids["delivered"], delivered=NOW - 60)
    await note(repo, ids["acted"], delivered=NOW - 120, acted=NOW - 60)
    await note(repo, ids["send_back"], kind="send_back")  # only a nudge is a note
    await note(repo, ids["two"], created=NOW - 900, delivered=NOW - 800)
    await note(repo, ids["two"], created=NOW - 30, runner="orca")  # the newest one shows
    await repo.execute("update tasks set status = 'done', done_confirmed_at = 1 where id = ?", (ids["done"],))
    await note(repo, ids["done"])
    return ids


def by_summary(tasks):
    return {t["summary"]: t for t in tasks}


EXPECTED = {
    "queued": {"state": "queued", "runner": "hermes", "at": NOW - 600},
    "delivered": {"state": "delivered", "runner": "hermes", "at": NOW - 60},
    "two": {"state": "queued", "runner": "orca", "at": NOW - 30},
}


async def test_the_epic_read_carries_each_tasks_note_in_flight(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed(repo)
    token = await add_token(repo, scopes="read")
    async with client_for(app) as c:
        epic = (await c.get("/api/epics/DEMO-E1", headers=bearer(token))).json()
        board = (await c.get("/api/projects/DEMO/tasks", headers=bearer(token))).json()
    rows = by_summary(epic["tasks"])
    cards = by_summary([t for lane in board["lanes"] for col in lane["tasks"].values() for t in col])
    for got in (rows, cards):
        assert {k: v["note"] for k, v in got.items() if "note" in v} == EXPECTED
        # acted on, another kind, a done task, no message at all: no key, so they read as before
        for name in ("plain", "acted", "send_back"):
            assert "note" not in got[name], name
    assert "note" not in rows["done"]


async def test_the_task_page_read_is_unchanged(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed(repo)
    token = await add_token(repo, scopes="read")
    async with client_for(app) as c:
        t = (await c.get("/api/tasks/DEMO-2", headers=bearer(token))).json()
    assert t["summary"] == "queued" and "note" not in t


async def test_the_note_costs_no_extra_d1_call():
    for read in (lambda repo: reads.epic_detail(repo, key="DEMO-E1", now=NOW),
                 lambda repo: reads.tasks_board(repo, project_key="DEMO", now=NOW)):
        db, repo = await counting_repo()
        await seed(repo)
        db.log.clear()
        await read(repo)
        with_notes = len(db.log)
        db2, repo2 = await counting_repo()
        await seed(repo2)
        await repo2.execute("delete from runner_messages")
        db2.log.clear()
        await read(repo2)
        assert with_notes == len(db2.log)
        # a column of the tasks select, never its own query
        notes = [sql for sql, _ in db.log if "runner_messages" in sql]
        assert len(notes) == 1 and "from tasks t join projects" in notes[0]
