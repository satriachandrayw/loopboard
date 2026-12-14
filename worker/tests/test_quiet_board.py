"""Quiet board (issue #16): the default task views show moving work and real questions; the rest of the todo
tasks sit in a Backlog one click away. Nothing is hidden for good: every task stays in the read with
`in_backlog`, and a parked task comes back by itself once it moves, gets a question, or has an epic and a goal.
"Waiting on you" (`waits_on_you`) means the task has a question of its own on Needs you."""
from loopboard import reads
from tests.test_reads import NOW, mk_epic, mk_item, mk_task

OWNER = "human:owner"


async def goal(repo, task_id, text="Ship the thing"):
    await repo.execute("update tasks set goal = ? where id = ?", (text, task_id))


async def ask(repo, task_id, question="Which plan?", code=None):
    await repo.execute("update tasks set question = ?, reply_code = ? where id = ?", (question, code, task_id))


async def views(repo, project="DEMO") -> dict:
    """Every task card of the project's Tasks board, by key."""
    b = await reads.tasks_board(repo, project_key=project, now=NOW)
    return {t["key"]: t for lane in b["lanes"] for col in b["columns"] for t in lane["tasks"][col]}


async def key_of(repo, task_id) -> str:
    return (await repo.first("select key from tasks where id = ?", (task_id,)))["key"]


# --- the rule ---

async def test_todo_with_an_epic_and_a_goal_is_on_the_default_view(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await goal(repo, t)
    v = (await views(repo))[await key_of(repo, t)]
    assert v["in_backlog"] is False


async def test_todo_without_a_goal_or_without_an_epic_sits_in_the_backlog(repo):
    e = await mk_epic(repo)
    no_goal = await mk_task(repo, epic_id=e)
    no_epic = await mk_task(repo)
    await goal(repo, no_epic)
    vs = await views(repo)
    assert vs[await key_of(repo, no_goal)]["in_backlog"] is True
    assert vs[await key_of(repo, no_epic)]["in_backlog"] is True


async def test_moving_work_is_always_on_the_default_view(repo):
    """In progress and review show with no epic and no goal (a plain epic-and-goal filter would hide them)."""
    running = await mk_task(repo, summary="running")
    await mk_item(repo, "c1", cat="in_progress", filing="standalone", task_id=running)
    reviewing = await mk_task(repo, summary="reviewing")
    await mk_item(repo, "o/r#1", cat="review", filing="standalone", source="github", task_id=reviewing)
    vs = await views(repo)
    assert vs[await key_of(repo, running)]["status"] == "in_progress"
    assert vs[await key_of(repo, reviewing)]["status"] == "review"
    assert not vs[await key_of(repo, running)]["in_backlog"] and not vs[await key_of(repo, reviewing)]["in_backlog"]


async def test_a_task_with_a_question_for_the_owner_is_on_the_default_view(repo):
    t = await mk_task(repo, waiting_on=OWNER)
    await ask(repo, t)
    v = (await views(repo))[await key_of(repo, t)]
    assert v["in_backlog"] is False and v["waits_on_you"] is True


async def test_an_open_pr_waiting_on_the_owner_counts_as_a_question(repo):
    t = await mk_task(repo, waiting_on="agent:a")
    await mk_item(repo, "o/r#2", cat="review", filing="standalone", source="github", waiting_on=OWNER, task_id=t)
    await repo.execute("update items set status_category = 'todo' where task_id = ?", (t,))
    v = (await views(repo))[await key_of(repo, t)]
    assert v["status"] == "todo" and v["needs_input"] and v["in_backlog"] is False


async def test_nothing_is_dropped_from_the_read(repo):
    """The backlog is a display group: every open task is still in the board read, flagged."""
    e = await mk_epic(repo)
    ids = [await mk_task(repo, epic_id=e), await mk_task(repo), await mk_task(repo, waiting_on=OWNER)]
    vs = await views(repo)
    assert {await key_of(repo, i) for i in ids} <= set(vs)
    ed = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert [t["in_backlog"] for t in ed["tasks"]] == [True]


async def test_done_tasks_are_never_in_the_backlog(repo):
    t = await mk_task(repo, status="done", confirmed=NOW)
    assert (await views(repo))[await key_of(repo, t)]["in_backlog"] is False


# --- a parked task comes back by itself ---

async def test_a_parked_task_returns_when_it_gains_an_epic_and_a_goal(repo):
    t = await mk_task(repo)
    k = await key_of(repo, t)
    assert (await views(repo))[k]["in_backlog"] is True
    e = await mk_epic(repo)
    await repo.execute("update tasks set epic_id = ? where id = ?", (e, t))
    assert (await views(repo))[k]["in_backlog"] is True  # an epic alone is not enough
    await goal(repo, t)
    assert (await views(repo))[k]["in_backlog"] is False


async def test_a_parked_task_returns_when_it_starts_moving(repo):
    t = await mk_task(repo)
    k = await key_of(repo, t)
    item = await mk_item(repo, "c9", cat="todo", filing="standalone", task_id=t)
    assert (await views(repo))[k]["in_backlog"] is True
    await repo.execute("update items set status_category = 'in_progress' where id = ?", (item,))
    assert (await views(repo))[k]["in_backlog"] is False


async def test_a_parked_task_returns_when_it_gets_a_question(repo):
    t = await mk_task(repo, waiting_on=OWNER)
    k = await key_of(repo, t)
    assert (await views(repo))[k]["in_backlog"] is True
    await ask(repo, t)
    assert (await views(repo))[k]["in_backlog"] is False


# --- "waiting on you" means a question of its own ---

async def test_a_waiter_with_no_question_does_not_wait_on_you(repo):
    t = await mk_task(repo, waiting_on=OWNER)
    v = (await views(repo))[await key_of(repo, t)]
    assert v["waiting_on"] == OWNER  # the stored waiter is unchanged
    assert v["waits_on_you"] is False


async def test_merged_not_live_work_waits_for_the_release_not_on_you(repo):
    t = await mk_task(repo, waiting_on=OWNER)
    await mk_item(repo, "o/r#3", cat="review", filing="standalone", source="github", waiting_on=OWNER,
                  merged=NOW - 60, task_id=t)
    v = (await views(repo))[await key_of(repo, t)]
    assert v["status"] == "review" and "merged_not_live" in v["flags"]
    assert v["in_backlog"] is False and v["waits_on_you"] is False


async def test_an_answered_question_no_longer_waits_on_you(repo):
    from tests.test_reads_decisions import mk_decision
    t = await mk_task(repo, waiting_on=OWNER)
    await ask(repo, t, code="D-7")
    await mk_decision(repo, "D-7", task_id=t)
    k = await key_of(repo, t)
    assert (await views(repo))[k]["waits_on_you"] is True
    await repo.execute("update decisions set status = 'answered' where reply_code = 'D-7'")
    assert (await views(repo))[k]["waits_on_you"] is False


async def test_the_task_page_carries_the_same_fields(repo):
    t = await mk_task(repo, waiting_on=OWNER)
    td = await reads.task_detail(repo, key=await key_of(repo, t), now=NOW)
    assert td["in_backlog"] is True and td["waits_on_you"] is False


# --- Needs you: only real questions, and merged-not-live work as one row per project ---

async def _mix(repo):
    """One project with every kind of task the live board had on 14 Dec."""
    e = await mk_epic(repo)
    asked = await mk_task(repo, epic_id=e, summary="asked", waiting_on=OWNER)
    await ask(repo, asked)
    stale = await mk_task(repo, summary="untriaged issue", waiting_on=OWNER)
    await mk_item(repo, "o/r#10", cat="backlog", filing="standalone", source="github-issues",
                  waiting_on="agent:hermes", task_id=stale)
    merged = []
    for n in (11, 12, 13):
        m = await mk_task(repo, summary=f"merged {n}", waiting_on=OWNER)
        await mk_item(repo, f"o/r#{n}", cat="review", filing="standalone", source="github", waiting_on=OWNER,
                      merged=NOW - n, task_id=m, title=f"PR {n}")
        merged.append(m)
    pr = await mk_task(repo, summary="open pr", waiting_on=OWNER)
    await mk_item(repo, "o/r#14", cat="review", filing="standalone", source="github", waiting_on=OWNER, task_id=pr)
    return asked, stale, merged, pr


async def test_needs_you_lists_only_tasks_with_a_question(repo):
    asked, stale, merged, pr = await _mix(repo)
    rows = await reads.needs_you(repo, now=NOW)
    tasks = [r for r in rows if r["kind"] == "task"]
    assert sorted(r["id"] for r in tasks) == sorted([asked, pr])
    assert all(r["question"] and not r["missing_question"] for r in tasks)
    vs = await views(repo)
    for r in tasks:
        assert vs[r["ref"]]["waits_on_you"] is True and vs[r["ref"]]["in_backlog"] is False


async def test_merged_not_live_work_is_one_release_row_per_project(repo):
    await _mix(repo)
    rel = [r for r in await reads.needs_you(repo, now=NOW) if r["kind"] == "release"]
    assert len(rel) == 1
    assert rel[0]["title"] == "DEMO: 3 merged, waiting for the release"
    assert [i["title"] for i in rel[0]["items"]] == ["PR 13", "PR 12", "PR 11"]


async def test_one_merged_change_reads_in_the_singular_form_too(repo):
    t = await mk_task(repo, waiting_on=OWNER)
    await mk_item(repo, "o/r#5", cat="review", filing="standalone", source="github", merged=NOW - 5, task_id=t)
    [rel] = [r for r in await reads.needs_you(repo, now=NOW) if r["kind"] == "release"]
    assert rel["title"] == "DEMO: 1 merged, waiting for the release"


async def test_every_task_waiting_on_you_on_the_default_view_is_on_needs_you(repo):
    """The two lists agree: "On you" on a card is exactly a task row on Needs you."""
    await _mix(repo)
    on_you = {k for k, v in (await views(repo)).items() if v["waits_on_you"]}
    listed = {r["ref"] for r in await reads.needs_you(repo, now=NOW) if r["kind"] == "task"}
    assert on_you == listed


# --- Stalled skips the backlog, as it skips parked work ---

async def test_stalled_leaves_out_backlog_tasks(repo):
    e = await mk_epic(repo)
    old = NOW - 30 * 86400
    parked = await mk_task(repo, epic_id=e, summary="no goal", last=old)
    shown = await mk_task(repo, epic_id=e, summary="with goal", last=old)
    await goal(repo, shown)
    ids = {r["id"] for r in await reads.stalled(repo, now=NOW) if r["kind"] == "task"}
    assert shown in ids and parked not in ids


async def test_stalled_no_question_rows_are_default_view_tasks_only(repo):
    e = await mk_epic(repo)
    parked = await mk_task(repo, summary="untriaged", waiting_on=OWNER)
    shown = await mk_task(repo, epic_id=e, summary="planned", waiting_on=OWNER)
    await goal(repo, shown)
    rows = {r["id"]: r for r in await reads.stalled(repo, now=NOW) if r["kind"] == "task"}
    assert parked not in rows
    assert rows[shown]["no_question"] is True
