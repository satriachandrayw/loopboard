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


async def test_needs_you_drops_the_review_row_while_his_merge_is_with_the_agent(repo):
    """Needs you does not ask "Merge PR …?" (or "Approve card …?") again while his Merge, Close or Send back is queued
    or delivered and not acted; the agent's follow-up question (its own ask task) stays, and so does a question asked
    in words on the task. Once the agent acts, the review row comes back."""
    from tests.test_reads import ask, mk_item
    e = await mk_epic(repo, waiting_on="agent:a")
    pr = await mk_task(repo, epic_id=e, summary="pr", waiting_on="human:o", last=NOW - 900)  # DEMO-1
    await mk_item(repo, "owner/sample#7", None, "review", source="github", waiting_on="human:o", task_id=pr)
    card = await mk_task(repo, epic_id=e, summary="card", waiting_on="human:o", last=NOW - 800)  # DEMO-2
    await mk_item(repo, "t_demo2", None, "review", waiting_on="human:o", task_id=card)
    worded = await mk_task(repo, epic_id=e, summary="worded", waiting_on="human:o", last=NOW - 700)  # DEMO-3
    await mk_item(repo, "owner/sample#8", None, "review", source="github", waiting_on="human:o", task_id=worded)
    await ask(repo, "DEMO-3", question="Merge #8 with an admin override?")
    await mk_task(repo, epic_id=e, summary="follow-up", waiting_on="human:o", last=NOW - 60)  # DEMO-4, the ask task
    await ask(repo, "DEMO-4", question="Sample #7 is blocked because CI is down. Merge it with an admin override?",
              reply_code="D-12")
    untouched = await mk_task(repo, epic_id=e, summary="untouched", waiting_on="human:o", last=NOW - 600)  # DEMO-5
    await mk_item(repo, "owner/sample#9", None, "review", source="github", waiting_on="human:o", task_id=untouched)

    async def listed():
        page = await reads.needs_you_page(repo, now=NOW, limit=50)
        return [(r["ref"], r["question"]) for r in page["rows"]], page["to_answer"]

    before, n_before = await listed()
    assert [ref for ref, _ in before] == ["DEMO-4", "DEMO-3", "DEMO-1", "DEMO-2", "DEMO-5"]
    await note(repo, pr, kind="merge", created=NOW - 120, delivered=NOW - 100)
    await note(repo, card, kind="send_back", created=NOW - 110)  # queued counts too
    await note(repo, worded, kind="close", created=NOW - 100, delivered=NOW - 90)
    await note(repo, untouched, kind="comment", created=NOW - 100)  # a nudge answers no review
    after, n_after = await listed()
    assert after == [r for r in before if r[0] not in ("DEMO-1", "DEMO-2")]
    assert n_after == n_before - 2
    await repo.execute("update runner_messages set acted_at = ? where task_id = ?", (NOW - 10, pr))
    assert [ref for ref, _ in (await listed())[0]] == ["DEMO-4", "DEMO-3", "DEMO-1", "DEMO-5"]


async def test_the_board_epic_card_stops_listing_a_review_already_sent(repo):
    """The project board's epic card lists what needs his input; a PR whose Merge is with the agent leaves that list,
    another PR stays, and with nothing left the card drops its needs-input flag. No extra D1 call."""
    from tests.test_reads import mk_item

    async def card():
        cols = (await reads.board(repo, now=NOW))["columns"]
        [c] = [c for col in cols for c in col["cards"]]
        return [a["task_key"] for a in c.get("needs_input", [])], "blocked_needs_input" in c["flags"]

    e = await mk_epic(repo)
    one = await mk_task(repo, epic_id=e, summary="one", waiting_on="human:o")  # DEMO-1
    await mk_item(repo, "owner/sample#7", None, "review", source="github", waiting_on="human:o", task_id=one)
    two = await mk_task(repo, epic_id=e, summary="two", waiting_on="human:o")  # DEMO-2
    await mk_item(repo, "owner/sample#8", None, "review", source="github", waiting_on="human:o", task_id=two)
    assert await card() == (["DEMO-1", "DEMO-2"], True)
    await note(repo, one, kind="merge", created=NOW - 120, delivered=NOW - 100)
    assert await card() == (["DEMO-2"], True)
    await note(repo, two, kind="close", created=NOW - 60)
    assert await card() == ([], False)


async def test_the_board_epic_card_in_review_is_not_your_review_once_sent(repo):
    """An epic in Review whose only review task waits on him reads `review · you` (Your review); once his Merge for
    it is with the agent, the card's review owner is the agent. Another review task still on him keeps it his."""
    from tests.test_reads import mk_item

    async def owner():
        cols = (await reads.board(repo, now=NOW))["columns"]
        [c] = [c for col in cols for c in col["cards"]]
        return c["column"], c["review_owner"]

    e = await mk_epic(repo)
    one = await mk_task(repo, epic_id=e, summary="one", waiting_on="human:o")
    await mk_item(repo, "owner/sample#7", None, "review", source="github", waiting_on="human:o", task_id=one)
    assert await owner() == ("review", "human")
    await note(repo, one, kind="merge", created=NOW - 120, delivered=NOW - 100)
    assert await owner() == ("review", "agent")
    two = await mk_task(repo, epic_id=e, summary="two", waiting_on="human:o")
    await mk_item(repo, "owner/sample#8", None, "review", source="github", waiting_on="human:o", task_id=two)
    assert await owner() == ("review", "human")


async def test_the_pending_costs_no_extra_d1_call():
    for read in (lambda repo: reads.epic_detail(repo, key="DEMO-E1", now=NOW),
                 lambda repo: reads.tasks_board(repo, project_key="DEMO", now=NOW),
                 lambda repo: reads.board(repo, project_key="DEMO", now=NOW),
                 lambda repo: reads.needs_you_page(repo, now=NOW, limit=50)):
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
