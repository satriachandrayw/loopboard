"""An epic's stage and waiting-on, worked out from its tasks and their linked work (GitHub issue #47), the way its
Next step already is (issue #10). Stage: idea, spec and plan stay set by hand while the epic has no linked work;
with work it follows the column (issue #69): build while any task is running or still to do, else review while any
work is handed over or merged but not live, else ship. Waiting-on: the holder of the task the epic's Next step names (an ask on the
owner, else the task in progress that moved last, else the first task to do), else the review task that moved last,
else the hand-set value. Done and canceled epics keep what was set. The stored `stage` and `waiting_on` stay in
the table and are written as before; the API shows the derived ones and keeps the stored ones beside them when
they differ (`stage_set`, `waiting_on_set`)."""
from loopboard import reads
from tests.test_reads import NOW, ask, col, mk_epic, mk_item, mk_task

H = 3600


async def card(repo, key="DEMO-E1"):
    return (await reads.epic_detail(repo, key=key, now=NOW))["epic"]


async def stage(repo, key="DEMO-E1"):
    return (await card(repo, key))["stage"]


async def waiting(repo, key="DEMO-E1"):
    return (await card(repo, key))["waiting_on"]


# Stage


async def test_no_linked_work_keeps_the_hand_set_stage(repo):
    e = await mk_epic(repo, stage="spec", waiting_on="agent:hermes")
    await mk_task(repo, epic_id=e, summary="write the spec", status="in_progress")
    await mk_task(repo, epic_id=e, summary="plan it")
    c = await card(repo)
    assert c["stage"] == "spec"
    assert "stage_set" not in c


async def test_unstarted_tracker_issues_and_asks_are_not_linked_work(repo):
    """An issue that only says what is wanted and a question to the owner are not work being built."""
    e = await mk_epic(repo, stage="plan", waiting_on="agent:hermes")
    await mk_item(repo, "owner/app#3", e, "backlog", source="github-issues")
    await mk_item(repo, "owner/app#4", e, "todo", source="github-issues")
    await mk_item(repo, "D-7", e, "todo", source="asks", waiting_on="human:owner")
    await mk_item(repo, "D-8", e, "done", source="hermes-asks", waiting_on="human:owner")
    assert await stage(repo) == "plan"


async def test_a_started_or_closed_tracker_issue_is_linked_work(repo):
    e = await mk_epic(repo, key="DEMO-E1", stage="plan")
    await mk_item(repo, "owner/app#20", e, "blocked", source="github-issues", waiting_on="source:github")
    await mk_item(repo, "owner/app#21", e, "review", source="github", merged=NOW - H)
    # A closed issue is finished work: with a running card beside it, the epic reads build from the card.
    e2 = await mk_epic(repo, key="DEMO-E2", stage="plan")
    await mk_item(repo, "owner/app#22", e2, "done", source="github-issues")
    t = await mk_task(repo, epic_id=e2, summary="live, issue still open")
    await mk_item(repo, "owner/app#24", None, "review", source="github", merged=NOW - H, live=NOW - 1, task_id=t)
    await mk_item(repo, "owner/app#25", None, "backlog", source="github-issues", task_id=t)
    assert [await stage(repo, k) for k in ("DEMO-E1", "DEMO-E2")] == ["build", "ship"]


async def test_open_work_reads_build(repo):
    e = await mk_epic(repo, stage="spec", waiting_on="agent:hermes")
    await mk_item(repo, "c1", e, "in_progress")  # a running card
    await mk_item(repo, "owner/app#5", e, "review", source="github", merged=NOW - H, live=NOW - 1)  # live PR
    c = await card(repo)
    assert (c["stage"], c["stage_set"]) == ("build", "spec")


async def test_queued_and_blocked_work_reads_build(repo):
    e = await mk_epic(repo, key="DEMO-E1", stage="idea")
    await mk_item(repo, "c1", e, "todo")  # a card queued for an agent
    e2 = await mk_epic(repo, key="DEMO-E2", stage="idea")
    await mk_item(repo, "c2", e2, "blocked", waiting_on="human:owner", reason="needs_input")
    e3 = await mk_epic(repo, key="DEMO-E3", stage="idea")
    await mk_item(repo, "owner/app#6", e3, "in_progress", source="github")  # a draft PR
    assert [await stage(repo, k) for k in ("DEMO-E1", "DEMO-E2", "DEMO-E3")] == ["build"] * 3


async def test_work_handed_over_for_review_reads_review(repo):
    e = await mk_epic(repo, stage="build")
    await mk_item(repo, "owner/app#7", e, "review", source="github", waiting_on="human:owner")
    await mk_item(repo, "c3", e, "done")
    assert await stage(repo) == "review"


async def test_merged_not_live_reads_review(repo):
    e = await mk_epic(repo, stage="build")
    await mk_item(repo, "owner/app#8", e, "review", source="github", merged=NOW - H)
    await mk_item(repo, "owner/app#9", e, "review", source="github", merged=NOW - H, live=NOW - 1)
    assert await stage(repo) == "review"


async def test_all_live_reads_ship_only_when_every_open_tasks_work_is_live(repo):
    """The open task's PR is live; only its tracker issue is still open, so nothing is left to build."""
    e = await mk_epic(repo, stage="build")
    await mk_item(repo, "c4", e, "done")
    t = await mk_task(repo, epic_id=e, summary="export button")
    await mk_item(repo, "owner/app#10", None, "review", source="github", merged=NOW - H, live=NOW - 1, task_id=t)
    await mk_item(repo, "owner/app#11", None, "backlog", source="github-issues", task_id=t)
    c = await card(repo)
    # the task reads Review: its pull request is merged, but its issue is still open (#46); so its epic's column
    assert (c["column"], c["stage"]) == ("review", "ship")


async def test_built_work_all_live_but_a_task_still_to_do_reads_build(repo):
    """Everything built so far is live, but a task has no live work yet: there is still building to do."""
    e = await mk_epic(repo, key="DEMO-E1", stage="build")
    await mk_item(repo, "owner/app#30", e, "review", source="github", merged=NOW - H, live=NOW - 1)
    await mk_task(repo, epic_id=e, summary="check it on the phone")  # no link at all
    e2 = await mk_epic(repo, key="DEMO-E2", stage="build")
    await mk_item(repo, "c30", e2, "done")
    await mk_item(repo, "owner/app#31", e2, "todo", source="github-issues")  # an issue nobody started
    c = await card(repo)
    assert (c["column"], c["stage"], c["stage_set"] if "stage_set" in c else None) == ("in_progress", "build", None)
    assert await stage(repo, "DEMO-E2") == "build"


async def test_a_hand_set_ship_with_a_task_still_to_do_reads_build(repo):
    """No linked work yet, so the hand-set stage would hold; but ship with a task still to do is not true."""
    e = await mk_epic(repo, key="DEMO-E1", stage="ship")
    await mk_item(repo, "owner/app#33", e, "backlog", source="github-issues")  # not started: not work
    e2 = await mk_epic(repo, key="DEMO-E2", stage="ship")  # nothing open at all: ship stays
    e3 = await mk_epic(repo, key="DEMO-E3", stage="spec")  # earlier stages set by hand stay
    await mk_task(repo, epic_id=e3, summary="write it")
    c = await card(repo)
    assert (c["stage"], c["stage_set"]) == ("build", "ship")
    assert [await stage(repo, k) for k in ("DEMO-E2", "DEMO-E3")] == ["ship", "spec"]
    assert e2 != e3


async def test_a_task_to_do_beside_one_in_review_reads_in_progress_and_build(repo):
    """Issue #69: the column and the stage say the same; Review only once no task is left to do."""
    e = await mk_epic(repo, stage="review")
    await mk_item(repo, "owner/app#40", e, "review", source="github", waiting_on="human:owner")
    await mk_item(repo, "c40", e, "done")
    t = await mk_task(repo, epic_id=e, summary="write the release note")
    c = await card(repo)
    assert (c["column"], c["stage"], c["review_owner"]) == ("in_progress", "build", None)
    row = (await reads.project_epics(repo, project_key="DEMO", now=NOW))["epics"][0]
    assert (row["column"], row["stage"]) == ("in_progress", "build")  # the Epics list says the same
    await repo.execute("update tasks set status = 'done', done_confirmed_at = ? where id = ?", (NOW, t))
    c = await card(repo)
    assert (c["column"], c["stage"], c["review_owner"]) == ("review", "review", "human")


async def test_a_started_epic_nobody_works_on_reads_in_progress_and_build(repo):
    """Issue #69: finished work and a task to do. Parked in Backlog, or with only questions answered, it stays put."""
    for n, (manual, source) in enumerate((("todo", "kanban"), ("backlog", "kanban"), ("todo", "hermes-asks")), 1):
        e = await mk_epic(repo, key=f"DEMO-E{n}", manual=manual, stage="build")
        await mk_item(repo, f"c5{n}", e, "done", source=source)
        await mk_task(repo, epic_id=e, summary="the rest")
    got = [await card(repo, f"DEMO-E{n}") for n in (1, 2, 3)]
    assert [(c["column"], c["stage"]) for c in got] == [
        ("in_progress", "build"), ("backlog", "build"), ("todo", "build")]


async def test_an_open_ask_beside_work_in_review_reads_in_progress_until_answered(repo):
    e = await mk_epic(repo, stage="build")
    await mk_item(repo, "owner/app#41", e, "review", source="github", merged=NOW - H)
    t = await mk_task(repo, epic_id=e, summary="pick a colour", waiting_on="human:owner")
    await mk_item(repo, "D-10", None, "todo", source="hermes-asks", waiting_on="human:owner", task_id=t)
    c = await card(repo)
    assert (c["column"], c["stage"]) == ("in_progress", "build")
    await repo.execute("update items set status_category = 'done' where external_id = 'D-10'")
    c = await card(repo)
    assert (c["column"], c["stage"]) == ("review", "review")


async def test_a_hand_set_stage_never_contradicts_the_column(repo):
    """No linked work: idea, spec and plan stay; build, review and ship give way to what the tasks say."""
    e = await mk_epic(repo, key="DEMO-E1", stage="review")
    await mk_task(repo, epic_id=e, summary="write it")
    e2 = await mk_epic(repo, key="DEMO-E2", stage="build")
    await mk_task(repo, epic_id=e2, summary="made by an agent", status="done")  # waits for a human to confirm
    e3 = await mk_epic(repo, key="DEMO-E3", stage="spec")
    await mk_task(repo, epic_id=e3, summary="the spec", status="done")
    got = [await card(repo, k) for k in ("DEMO-E1", "DEMO-E2", "DEMO-E3")]
    assert [(c["column"], c["stage"]) for c in got] == [("todo", "build"), ("review", "review"), ("review", "spec")]


async def test_a_queued_link_on_a_task_in_review_reads_review(repo):
    """The task is in review, so the epic is: its queued card does not make the stage say build."""
    e = await mk_epic(repo, stage="build")
    t = await mk_task(repo, epic_id=e, summary="export button")
    await mk_item(repo, "owner/app#42", None, "review", source="github", task_id=t)
    await mk_item(repo, "c42", None, "todo", task_id=t)
    c = await card(repo)
    assert (c["column"], c["stage"]) == ("review", "review")


async def test_an_open_ask_is_a_task_still_to_do(repo):
    """A question to the owner is open work (issue #69): all the work is live, but the epic is not shipped."""
    e = await mk_epic(repo, stage="review")
    await mk_item(repo, "owner/app#32", e, "review", source="github", merged=NOW - H, live=NOW - 1)
    t = await mk_task(repo, epic_id=e, summary="pick a colour", waiting_on="human:owner")
    await mk_item(repo, "D-9", None, "todo", source="hermes-asks", waiting_on="human:owner", task_id=t)
    await mk_task(repo, epic_id=e, summary="finished by hand", status="done", confirmed=NOW - H)
    assert await stage(repo) == "build"


async def test_done_epic_keeps_the_hand_set_stage(repo):
    e = await mk_epic(repo, stage="build", done_at=NOW - H)
    await mk_item(repo, "owner/app#11", e, "review", source="github", merged=NOW - H, live=NOW - 1)
    c = await card(repo)
    assert (c["column"], c["stage"]) == ("done", "build")
    assert "stage_set" not in c


async def test_canceled_epic_keeps_the_hand_set_stage_and_waiter(repo):
    e = await mk_epic(repo, stage="plan", manual="canceled", waiting_on="agent:hermes")
    await mk_item(repo, "c5", e, "in_progress", waiting_on="agent:worker")
    c = await card(repo)
    assert (c["column"], c["stage"], c["waiting_on"]) == ("canceled", "plan", "agent:hermes")


async def test_canceled_tasks_and_ignored_links_are_not_work(repo):
    e = await mk_epic(repo, stage="spec")
    t = await mk_task(repo, epic_id=e, summary="dropped", status="canceled")
    await mk_item(repo, "c6", None, "in_progress", task_id=t)
    await mk_item(repo, "c7", e, "in_progress", filing="epic")
    await repo.execute("update items set filing = 'ignored' where external_id = 'c7'")
    assert await stage(repo) == "spec"


async def test_the_board_card_carries_the_derived_stage(repo):
    e = await mk_epic(repo, stage="spec")
    await mk_item(repo, "c8", e, "in_progress")
    c = col(await reads.board(repo, now=NOW), "in_progress")["cards"][0]
    assert (c["stage"], c["stage_set"]) == ("build", "spec")


# Waiting-on


async def test_an_open_ask_on_the_owner_makes_the_epic_wait_on_him(repo):
    e = await mk_epic(repo, waiting_on="agent:hermes")
    await mk_task(repo, epic_id=e, summary="running", status="in_progress", waiting_on="agent:worker")
    await mk_task(repo, epic_id=e, summary="decide", waiting_on="human:owner")
    await ask(repo, "DEMO-2", question="Plan A or B?")
    c = await card(repo)
    assert (c["waiting_on"], c["waiting_on_set"]) == ("human:owner", "agent:hermes")


async def test_a_pr_waiting_for_his_review_names_him_from_the_pr(repo):
    e = await mk_epic(repo, waiting_on="agent:hermes")
    t = await mk_task(repo, epic_id=e, summary="add export", waiting_on="agent:worker")
    await mk_item(repo, "owner/app#12", None, "review", source="github", waiting_on="human:owner", task_id=t)
    assert await waiting(repo) == "human:owner"


async def test_an_agents_task_in_progress_makes_the_epic_wait_on_that_agent(repo):
    e = await mk_epic(repo, waiting_on="human:owner")
    await mk_task(repo, epic_id=e, summary="later", waiting_on="agent:planner")
    await mk_task(repo, epic_id=e, summary="quiet", status="in_progress", waiting_on="agent:old", last=NOW - 9 * H)
    await mk_task(repo, epic_id=e, summary="busy", status="in_progress", waiting_on="agent:worker", last=NOW - H)
    assert await waiting(repo) == "agent:worker"


async def test_a_running_link_that_waits_on_its_source_names_its_agent(repo):
    """A runner item reports `source:<runner>` while its agent works; the agent that owns it holds the step."""
    e = await mk_epic(repo, waiting_on="agent:hermes")
    t = await mk_task(repo, epic_id=e, summary="the run", waiting_on="source:runner")
    i = await mk_item(repo, "w1", None, "in_progress", waiting_on="source:runner", task_id=t)
    await repo.execute("update items set owner = 'agent:worker' where id = ?", (i,))
    assert await waiting(repo) == "agent:worker"


async def test_a_running_link_with_no_agent_keeps_the_tasks_waiter(repo):
    e = await mk_epic(repo, waiting_on="agent:hermes")
    t = await mk_task(repo, epic_id=e, summary="checks", waiting_on="source:CI")
    await mk_item(repo, "owner/app#13", None, "in_progress", source="github", waiting_on="source:CI", task_id=t)
    assert await waiting(repo) == "source:CI"


async def test_only_tasks_to_do_the_first_ones_waiter(repo):
    e = await mk_epic(repo, waiting_on="human:owner")
    await mk_task(repo, epic_id=e, summary="finished", status="done")
    await mk_task(repo, epic_id=e, summary="spec", waiting_on="agent:planner")
    await mk_task(repo, epic_id=e, summary="build", waiting_on="agent:worker")
    assert await waiting(repo) == "agent:planner"


async def test_only_review_left_the_review_task_that_moved_last(repo):
    e = await mk_epic(repo, waiting_on="agent:hermes")
    t1 = await mk_task(repo, epic_id=e, summary="old pr", waiting_on="agent:old", last=NOW - 9 * H)
    await mk_item(repo, "owner/app#14", None, "review", source="github", waiting_on="agent:old", task_id=t1,
                  last=NOW - 9 * H)
    t2 = await mk_task(repo, epic_id=e, summary="new pr", waiting_on="source:CI", last=NOW - H)
    await mk_item(repo, "owner/app#15", None, "review", source="github", waiting_on="source:CI", task_id=t2,
                  last=NOW - H)
    assert await waiting(repo) == "source:CI"


async def test_nothing_open_keeps_the_hand_set_waiter(repo):
    e = await mk_epic(repo, waiting_on="agent:planner", stage="spec")
    await mk_task(repo, epic_id=e, summary="finished", status="done", confirmed=NOW - H)
    await mk_task(repo, epic_id=e, summary="dropped", status="canceled")
    c = await card(repo)
    assert c["waiting_on"] == "agent:planner"
    assert "waiting_on_set" not in c
    await mk_epic(repo, key="DEMO-E2", waiting_on="human:owner")  # no tasks at all
    assert await waiting(repo, "DEMO-E2") == "human:owner"


async def test_the_epics_own_question_keeps_it_on_the_owner(repo):
    """An epic asked by hand (its own question, waiting on the owner) is his turn whatever its tasks do."""
    e = await mk_epic(repo, waiting_on="human:owner")
    await repo.execute("update epics set question = 'Approve the spec?', answer_how = 'Reply:', reply_code = 'ok' "
                       "where id = ?", (e,))
    await mk_task(repo, epic_id=e, summary="build", status="in_progress", waiting_on="agent:worker")
    assert await waiting(repo) == "human:owner"


async def test_a_done_epic_keeps_the_hand_set_waiter(repo):
    e = await mk_epic(repo, waiting_on="agent:hermes", done_at=NOW - H)
    await mk_item(repo, "c9", e, "done", waiting_on="agent:worker")
    assert await waiting(repo) == "agent:hermes"


# Where the derived waiter is read


async def test_board_filter_reads_the_derived_waiter(repo):
    e1 = await mk_epic(repo, key="DEMO-E1", waiting_on="human:owner")
    await mk_task(repo, epic_id=e1, summary="build", status="in_progress", waiting_on="agent:worker")
    e2 = await mk_epic(repo, key="DEMO-E2", waiting_on="agent:hermes")
    await mk_task(repo, epic_id=e2, summary="decide", waiting_on="human:owner")
    await ask(repo, "DEMO-2", question="Go?")
    keys = lambda b: sorted(c["key"] for x in b["columns"] for c in x["cards"])  # noqa: E731
    assert keys(await reads.board(repo, now=NOW, waiting_on="human")) == ["DEMO-E2"]
    assert keys(await reads.board(repo, now=NOW, waiting_on="agent")) == ["DEMO-E1"]


async def test_needs_you_lists_an_epic_only_for_its_own_wait(repo):
    """A task's ask has its own row; an epic set to wait on the owner while an agent holds its next step does not
    list; an epic with its own question, or with nothing open, still does."""
    e1 = await mk_epic(repo, key="DEMO-E1", waiting_on="human:owner")
    await mk_task(repo, epic_id=e1, summary="build", waiting_on="agent:worker")
    e2 = await mk_epic(repo, key="DEMO-E2", waiting_on="human:owner")
    await repo.execute("update epics set question = 'Approve the spec?', answer_how = 'Reply:', reply_code = 'ok' "
                       "where id = ?", (e2,))
    await mk_task(repo, epic_id=e2, summary="build", status="in_progress", waiting_on="agent:worker")
    await mk_epic(repo, key="DEMO-E3", waiting_on="human:owner")
    e4 = await mk_epic(repo, key="DEMO-E4", waiting_on="human:owner")
    await mk_task(repo, epic_id=e4, summary="decide", waiting_on="human:owner")
    await ask(repo, "DEMO-3", question="Which one?", answer_how="Reply:", reply_code="w1")
    rows = await reads.needs_you(repo, now=NOW)
    assert sorted(r["ref"] for r in rows if r["kind"] == "epic") == ["DEMO-E2", "DEMO-E3"]
    assert [r["ref"] for r in rows if r["kind"] == "task"] == ["DEMO-3"]


async def test_awaiting_approval_only_while_the_hand_set_wait_holds(repo):
    e1 = await mk_epic(repo, key="DEMO-E1", stage="spec", waiting_on="human:owner")
    e2 = await mk_epic(repo, key="DEMO-E2", stage="spec", waiting_on="human:owner")
    await mk_task(repo, epic_id=e2, summary="draft the spec", waiting_on="agent:planner")
    assert "awaiting_approval" in (await card(repo, "DEMO-E1"))["flags"]
    assert "awaiting_approval" not in (await card(repo, "DEMO-E2"))["flags"]
    assert e1 != e2


async def test_stalled_list_groups_an_epic_by_its_derived_waiter(repo):
    e = await mk_epic(repo, waiting_on="human:owner", last=NOW - 30 * 24 * H)
    await mk_item(repo, "c10", e, "in_progress", waiting_on="agent:worker", last=NOW - 30 * 24 * H)
    rows = await reads.stalled(repo, now=NOW, waiting_on="agent")
    assert ("epic", "DEMO-E1", "agent:worker") in [(r["kind"], r["ref"], r["waiting_on"]) for r in rows]


async def test_stored_fields_are_unchanged(repo):
    """The table keeps what was set: deriving is read-only."""
    e = await mk_epic(repo, stage="spec", waiting_on="agent:hermes")
    await mk_item(repo, "c11", e, "in_progress", waiting_on="agent:worker")
    await reads.board(repo, now=NOW)
    await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    row = await repo.first("select stage, waiting_on from epics where id = ?", (e,))
    assert (row["stage"], row["waiting_on"]) == ("spec", "agent:hermes")
