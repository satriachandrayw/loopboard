"""A review action in flight on the epic page and the tasks board (loopboard#57).

Once the owner presses Merge, Close or Send back, the task's row says the request is with the agent until the agent
acts on it: the epic read and the tasks board carry the newest such message the runner has not acted on as the task
view's `pending` ({kind, state, runner, at}, `at` when he sent it), read as a column of the tasks select like the
nudge's `note`, so neither read costs one more D1 call. Without one, the view has no `pending` key.
"""
from loopboard import reads
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_task
from tests.test_reads_cost import counting_repo
from tests.test_row_note import by_summary, note


async def seed(repo):
    e = await mk_epic(repo, waiting_on="human:o")
    ids = {name: await mk_task(repo, epic_id=e, summary=name, waiting_on="human:o")
           for name in ("plain", "merge", "close", "send_back", "acted", "nudge", "two", "done")}
    await note(repo, ids["merge"], kind="merge", created=NOW - 600, delivered=NOW - 580)
    await note(repo, ids["close"], kind="close", created=NOW - 300)
    await note(repo, ids["send_back"], kind="send_back", created=NOW - 200, delivered=NOW - 190, runner="orca")
    await note(repo, ids["acted"], kind="merge", created=NOW - 900, delivered=NOW - 890, acted=NOW - 100)
    await note(repo, ids["nudge"], created=NOW - 60)  # a nudge is a note, not a pending review action
    await note(repo, ids["two"], kind="merge", created=NOW - 900, delivered=NOW - 890)
    await note(repo, ids["two"], kind="send_back", created=NOW - 30)  # the newest one shows
    await repo.execute("update tasks set status = 'done', done_confirmed_at = 1 where id = ?", (ids["done"],))
    await note(repo, ids["done"], kind="merge")
    return ids


EXPECTED = {
    "merge": {"kind": "merge", "state": "delivered", "runner": "hermes", "at": NOW - 600},
    "close": {"kind": "close", "state": "queued", "runner": "hermes", "at": NOW - 300},
    "send_back": {"kind": "send_back", "state": "delivered", "runner": "orca", "at": NOW - 200},
    "two": {"kind": "send_back", "state": "queued", "runner": "hermes", "at": NOW - 30},
}


async def test_the_epic_read_and_the_board_carry_each_tasks_pending_review_action(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed(repo)
    token = await add_token(repo, scopes="read")
    async with client_for(app) as c:
        epic = (await c.get("/api/epics/DEMO-E1", headers=bearer(token))).json()
        board = (await c.get("/api/projects/DEMO/tasks", headers=bearer(token))).json()
    rows = by_summary(epic["tasks"])
    cards = by_summary([t for lane in board["lanes"] for col in lane["tasks"].values() for t in col])
    for got in (rows, cards):
        assert {k: v["pending"] for k, v in got.items() if "pending" in v} == EXPECTED
        # nothing sent, acted on, only a nudge: no key, so they read as before
        for name in ("plain", "acted", "nudge"):
            assert "pending" not in got[name], name
        assert got["nudge"]["note"]["state"] == "queued"  # the nudge's own sign is untouched
    assert "pending" not in rows["done"]


async def test_the_epic_next_step_passes_a_review_already_sent(repo):
    """The epic page's Next step (and the task page's epic line) skip a PR ask whose Merge is with the agent: the
    owner answered it. The derived epic waiter keeps the rule it had."""
    from tests.test_reads import mk_item
    e = await mk_epic(repo)
    sent = await mk_task(repo, epic_id=e, summary="Merge sent", waiting_on="human:o", last=NOW - 900)  # DEMO-1
    await mk_item(repo, "owner/app#12", None, "review", source="github", waiting_on="human:o", task_id=sent)
    other = await mk_task(repo, epic_id=e, summary="Still to review", waiting_on="human:o", last=NOW - 60)  # DEMO-2
    await mk_item(repo, "owner/app#13", None, "review", source="github", waiting_on="human:o", task_id=other)
    before = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]
    assert before["next_up"]["task_key"] == "DEMO-1"  # the older ask
    await note(repo, sent, kind="merge", created=NOW - 120, delivered=NOW - 100)
    after = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]
    assert after["next_up"]["task_key"] == "DEMO-2"
    assert after["waiting_on"] == before["waiting_on"]
    task = await reads.task_detail(repo, key="DEMO-2", now=NOW)
    assert task["epic_next_up"]["task_key"] == "DEMO-2"
    # acted on: it asks again
    await repo.execute("update runner_messages set acted_at = ? where task_id = ?", (NOW - 10, sent))
    assert (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]["next_up"]["task_key"] == "DEMO-1"


async def test_the_pending_costs_no_extra_d1_call():
    for read in (lambda repo: reads.epic_detail(repo, key="DEMO-E1", now=NOW),
                 lambda repo: reads.tasks_board(repo, project_key="DEMO", now=NOW)):
        db, repo = await counting_repo()
        await seed(repo)
        db.log.clear()
        await read(repo)
        with_pending = len(db.log)
        db2, repo2 = await counting_repo()
        await seed(repo2)
        await repo2.execute("delete from runner_messages")
        db2.log.clear()
        await read(repo2)
        assert with_pending == len(db2.log)
        # a column of the tasks select, never its own query
        sent = [sql for sql, _ in db.log if "'merge', 'close', 'send_back'" in sql]
        assert len(sent) == 1 and "from tasks t join projects" in sent[0]
