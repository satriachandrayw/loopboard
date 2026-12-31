"""A question its agent marked as optional stands under Later, can be answered, and waits on nobody (loopboard#122)."""
import pytest

from loopboard import cron, merged_questions, reads
from tests import test_ingest
from tests.test_auth import NOW, access_app, add_token
from tests.test_decision_task_mirror import ask, task_of
from tests.test_decisions_api import owner
from tests.test_ingest import T1, T2, mk_epic
from tests.test_reads import mk_item, mk_task

T3 = "2026-11-12T11:00:00+07:00"
DAY = 86400


async def mirror_board(make_app):
    app, repo = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    t = await add_token(repo, name="asker", scopes="ingest", source="asks")
    for n in (1, 2):
        await mk_epic(repo, f"DEMO-E{n}")
        await mk_task(repo, epic_id=n, summary=f"Card {n}")  # DEMO-1 in DEMO-E1, DEMO-2 in DEMO-E2
    return app, repo, t


async def post(client_for, app, t, items):
    return await test_ingest.post(client_for, app, t, items, source="asks")


async def page(repo):
    return await reads.needs_you_page(repo, now=NOW, limit=50)


async def listed(repo):
    return [(r["reply_code"], r["ask_kind"], r.get("optional", False)) for r in (await page(repo))["rows"]]


async def counts(repo):
    """Every number and mark that says something waits on the owner."""
    board = await reads.board(repo, now=NOW)
    epics = await reads.project_epics(repo, project_key="DEMO", now=NOW)
    status = await reads.project_status(repo, project_key="DEMO", now=NOW)
    lanes = (await reads.tasks_board(repo, project_key="DEMO", now=NOW))["lanes"]
    return {
        "inbox": (await page(repo))["to_answer"], "stalled": sorted(r["ref"] for r in await reads.stalled(repo, now=NOW + 30 * DAY)),
        "board": [{k: v for k, v in c.items() if k not in ("waiting_since", "last_activity_at")} for col in board["columns"] for c in col["cards"]],
        "epics": epics, "status": {k: status[k] for k in ("headline", "needs", "forgotten")}, "progress": [ln["epic"] for ln in lanes],
        "work": {k: v for k, v in (await reads.task_card(repo, key="DEMO-1", now=NOW)).items()},
    }


async def test_it_lists_under_later_and_counts_nowhere(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-1", task="DEMO-2")])
    before = await counts(repo)
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", options=["Yes", "No"], optional=True), ask("D-3", optional=True)])
    assert await listed(repo) == [("D-1", "decide", False), ("D-2", "later", True), ("D-3", "later", True)]
    assert await counts(repo) == before
    row = (await page(repo))["rows"][1]
    assert row["decision"]["options"] == ["Yes", "No"] and row["decision"]["optional"] is True
    assert row["waiting_on"] is None and row["reasons"] == ["optional question"]


async def test_its_task_and_the_work_say_so_and_keep_the_form(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", options=["Yes", "No"], optional=True)])
    mine = await reads.task_detail(repo, key=(await task_of(repo, "D-2"))["key"], now=NOW)
    assert (mine["optional"], mine["waits_on_you"], mine["waiting_on"], mine["flags"]) == (True, False, None, [])
    assert (mine["ask"]["ask_kind"], mine["ask"]["optional"], mine["ask"]["reply_code"]) == ("later", True, "D-2")
    work = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert work["ask"] is None and "decision_ask" not in work and "decisions_open" not in work and not work["waits_on_you"]
    (a,) = work["open_asks"]
    assert (a["reply_code"], a["optional"], a["ask_kind"], a["decision"]["options"]) == ("D-2", True, "later", ["Yes", "No"])


async def test_it_moves_up_when_required_and_back(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", optional=True)])
    r = await post(client_for, app, t, [ask("D-2", task="DEMO-1")])  # the field left out, nothing else changed
    assert r.json()["decisions_updated"] == 1
    assert await listed(repo) == [("D-2", "decide", False)] and (await page(repo))["to_answer"] == 1
    assert (await reads.task_card(repo, key="DEMO-1", now=NOW))["waits_on_you"]
    assert (await repo.first("select board_column from epics where key = 'DEMO-E1'"))["board_column"] == "todo"
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", optional=True)])
    assert await listed(repo) == [("D-2", "later", True)] and (await page(repo))["to_answer"] == 0
    again = await post(client_for, app, t, [ask("D-2", task="DEMO-1", optional=True)])
    assert again.json()["decisions_updated"] == 0


async def test_answering_it_closes_it_like_any_other(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-2", options=["Yes", "No"], optional=True)])
    seq = (await page(repo))["rows"][0]["decision"]["seq"]
    async with client_for(app) as c:
        r = await c.post("/api/decisions/D-2/answer", headers=owner(), json={"option": "a", "expected_seq": seq})
    assert r.status_code == 200, r.text
    assert await listed(repo) == [] and (await task_of(repo, "D-2"))["status"] == "done"


@pytest.mark.parametrize("status", ["done", "review"])
async def test_an_epic_is_done_or_in_review_beside_it(make_app, client_for, status):
    app, repo, t = await mirror_board(make_app)
    await repo.execute("update tasks set status = ?, done_confirmed_at = case when ? = 'done' then 1 end where key = 'DEMO-1'", (status, status))
    before = await counts(repo)
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", optional=True)])
    assert (await task_of(repo, "D-2"))["epic_id"] == 1
    assert await counts(repo) == before and await listed(repo) == [("D-2", "later", True)]


async def test_a_merge_question_he_may_leave_takes_nothing_away(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await repo.execute("update tasks set waiting_on = 'human:owner' where key = 'DEMO-1'")
    await mk_item(repo, "acme/app#7", 1, cat="review", task_id=1, filing="epic", source="github", waiting_on="human:owner")
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", optional=True)])
    await repo.execute("update decisions set question = 'Merge app#7 now?'")
    assert [r[0] for r in await listed(repo)] == ["merge app#7", "D-2"]


async def test_one_on_a_merged_away_task_still_lists(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-2", optional=True)])
    await repo.execute("update tasks set status = 'canceled', merged_into = 1 where reply_code = 'D-2'")
    await merged_questions.settle(repo, now=NOW)
    assert await listed(repo) == [("D-2", "later", True)]
    assert (await page(repo))["to_answer"] == 0


async def test_it_never_stalls(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-2", task="DEMO-1", optional=True)])
    await cron.run_stall_transitions(repo, now=NOW + 60 * DAY)
    assert (await task_of(repo, "D-2"))["stalled_since"] is None


async def test_reopened_it_is_what_its_agent_says_now(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-2")])
    await post(client_for, app, t, [ask("D-2", status="moot", at=T2)])
    await post(client_for, app, t, [ask("D-2", at=T3, optional=True)])
    assert await listed(repo) == [("D-2", "later", True)]


async def test_only_true_and_false_are_taken(make_app, client_for):
    app, repo, t = await mirror_board(make_app)
    assert (await post(client_for, app, t, [ask("D-2", optional="yes")])).status_code == 422
    assert (await post(client_for, app, t, [ask("D-2", at=T1, optional=False)])).status_code == 200
    assert await listed(repo) == [("D-2", "decide", False)]
