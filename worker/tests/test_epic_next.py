"""The epic's next step, worked out from its tasks (issue #10): the oldest ask waiting on the human, else the task in
progress that moved last, else the first task to do, else none. The hand-written `next_step` stays stored and in the
API, but no longer decides what the pages show."""
from loopboard import reads
from tests.test_reads import NOW, ask, mk_epic, mk_item, mk_task

PR_URL = "https://github.com/owner/app/pull/12"


async def goal(repo, key, text):
    await repo.execute("update tasks set goal = ? where key = ?", (text, key))


async def epic_next(repo, key="DEMO-E1"):
    return (await reads.epic_detail(repo, key=key, now=NOW))["epic"]["next_up"]


async def test_oldest_ask_waiting_on_the_human_comes_first(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e, summary="running", status="in_progress", last=NOW)          # DEMO-1
    await mk_task(repo, epic_id=e, summary="newer ask", waiting_on="human:owner", last=NOW - 10)  # DEMO-2
    await ask(repo, "DEMO-2", question="Ship it?")
    await mk_task(repo, epic_id=e, summary="older ask", waiting_on="human:owner", last=NOW - 99)  # DEMO-3
    await ask(repo, "DEMO-3", question="Which plan, A or B?")
    await goal(repo, "DEMO-3", "Pick the launch plan.")
    assert await epic_next(repo) == {
        "kind": "ask", "task_key": "DEMO-3", "title": "Pick the launch plan.",
        "ask": {"kind": "question", "text": "Which plan, A or B?", "url": None, "ref": None, "source": None}}


async def test_a_pr_waiting_on_the_human_is_an_ask_with_its_link(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, summary="Add the export button")
    await mk_item(repo, "owner/app#12", None, "review", source="github", waiting_on="human:owner", task_id=t)
    await repo.execute("update items set url = ? where external_id = 'owner/app#12'", (PR_URL,))
    assert await epic_next(repo) == {
        "kind": "ask", "task_key": "DEMO-1", "title": "Add the export button",
        "ask": {"kind": "pr", "text": "PR #12 waiting for your review", "url": PR_URL, "ref": "owner/app#12",
                "source": "github"}}


async def test_an_input_ask_with_no_words_of_its_own_carries_no_text(repo):
    """An item blocked on the human with no question of its own gives only an id ("kanban c9 needs your input"):
    the line then names the task instead."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, summary="Choose the colours")
    await mk_item(repo, "c9", None, "blocked", waiting_on="human:owner", reason="needs_input", task_id=t)
    n = await epic_next(repo)
    assert (n["kind"], n["task_key"], n["ask"]["kind"], n["ask"]["text"]) == ("ask", "DEMO-1", "input", None)


async def test_without_an_ask_the_task_in_progress_that_moved_last(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e, summary="todo first")
    await mk_task(repo, epic_id=e, summary="quiet run", status="in_progress", last=NOW - 500)
    await mk_task(repo, epic_id=e, summary="busy run", status="in_progress", last=NOW - 5)
    await mk_task(repo, epic_id=e, summary="stale waiter", waiting_on="human:owner")  # no question: no ask
    assert await epic_next(repo) == {"kind": "in_progress", "task_key": "DEMO-3", "title": "busy run", "ask": None}


async def test_a_linked_running_item_counts_as_in_progress_and_as_movement(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e, summary="hand run", status="in_progress", last=NOW - 50)
    await mk_item(repo, "k1", e, "in_progress", title="linked run", last=NOW - 1)
    n = await epic_next(repo)
    assert (n["kind"], n["task_key"], n["title"]) == ("in_progress", "DEMO-2", "linked run")


async def test_with_only_tasks_to_do_the_first_one(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e, summary="done already", status="done")
    await mk_task(repo, epic_id=e, summary="write the spec")
    await mk_task(repo, epic_id=e, summary="build it")
    await goal(repo, "DEMO-2", "The spec is written and approved.")
    assert await epic_next(repo) == {"kind": "todo", "task_key": "DEMO-2",
                                     "title": "The spec is written and approved.", "ask": None}


async def test_nothing_to_say_gives_none_and_the_stored_line_is_not_used(repo):
    e = await mk_epic(repo)
    await repo.execute("update epics set next_step = 'Start-when decision only.' where id = ?", (e,))
    await mk_task(repo, epic_id=e, summary="finished", status="done")
    await mk_task(repo, epic_id=e, summary="dropped", status="canceled")
    await mk_task(repo, epic_id=e, summary="agent review", status="review")
    d = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert d["epic"]["next_up"] is None
    assert d["epic"]["next_step"] == "Start-when decision only."  # still stored and read for agents


async def test_an_epic_with_no_tasks_has_no_next_step(repo):
    await mk_epic(repo)
    assert await epic_next(repo) is None


async def test_answering_the_ask_moves_the_line_to_the_next_rule(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e, summary="decide", waiting_on="human:owner")
    await ask(repo, "DEMO-1", question="Go?")
    await mk_task(repo, epic_id=e, summary="build", status="in_progress")
    assert (await epic_next(repo))["kind"] == "ask"
    await ask(repo, "DEMO-1", question=None, waiting_on="agent:a")  # answered: the agent holds it again
    assert (await epic_next(repo))["task_key"] == "DEMO-2"
    await ask(repo, "DEMO-2", status="done")
    assert (await epic_next(repo)) == {"kind": "todo", "task_key": "DEMO-1", "title": "decide", "ask": None}


async def test_task_page_carries_its_epics_next_step_by_the_same_rule(repo):
    e = await mk_epic(repo)
    await repo.execute("update epics set next_step = 'Write the plan.' where id = ?", (e,))
    await mk_task(repo, epic_id=e, summary="this task")
    await mk_task(repo, epic_id=e, summary="the run", status="in_progress")
    d = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert d["epic_next_up"] == {"kind": "in_progress", "task_key": "DEMO-2", "title": "the run", "ask": None}
    assert d["epic_next_step"] == "Write the plan."  # kept in the API for older readers
    lone = await mk_task(repo, summary="no epic")
    key = (await repo.first("select key from tasks where id = ?", (lone,)))["key"]
    assert (await reads.task_detail(repo, key=key, now=NOW))["epic_next_up"] is None


async def test_the_board_does_not_carry_the_next_step(repo):
    """Only the two pages read it: the board's cards stay as they were."""
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e, summary="the run", status="in_progress")
    b = await reads.board(repo, now=NOW)
    assert all("next_up" not in c for col in b["columns"] for c in col["cards"])


async def test_a_next_task_that_only_waits_carries_its_wait(repo):
    """loopboard#133: the epic's Next says that its task waits, for what, until when and who goes on then."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, summary="Count the orders", status="in_progress", waiting_on="agent:bot", last=NOW)
    i = await mk_item(repo, "bot#1", source="orca", filing="standalone", waiting_on="source:orca", task_id=t, last=NOW - 60)
    await repo.execute("update items set next_step = 'Live; counted on Monday', owner = 'agent:bot', wait_known = 1, wait_until = ? where id = ?", (NOW + 9000, i))
    up = await epic_next(repo)
    assert up["task_key"] == "DEMO-1"
    assert up["wait"] == {"what": "Live; counted on Monday", "until": NOW + 9000, "event": None, "state": "booked", "agent": "bot"}
