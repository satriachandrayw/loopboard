"""Work the owner put on hold does not ask him what happens next (loopboard#110): the `on-hold` label of its pull request says so."""
import json

import pytest

from loopboard import reads, runner_queue as rq
from tests.test_reads import NOW, mk_epic, mk_item, mk_task

LABEL = json.dumps(["bug", "on-hold"])


async def world(repo, labels=LABEL, issue="in_progress", **pr):
    """DEMO-1 as the live case: an issue assigned to him, and its open pull request."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, summary="Glasses", waiting_on="human:owner")
    await mk_item(repo, "OPS-3", e, source="paperclip", task_id=t, cat=issue, waiting_on="human:owner")
    p = await mk_item(repo, "acme/app#416", e, source="github", task_id=t, cat="review", **{"waiting_on": "human:owner", **pr})
    await repo.execute("update items set labels = ? where id = ?", (labels, p))
    return t, p


async def asks(repo):
    return [r["question"] for r in await reads.needs_you(repo, now=NOW)]


@pytest.mark.parametrize("label", ["on-hold", "On hold", "on_hold", "hold"])
@pytest.mark.parametrize("waiter", ["human:owner", "source:CI", "agent:builder"])
async def test_held_work_asks_nothing_and_says_so(repo, label, waiter):
    await world(repo, json.dumps([label]), waiting_on=waiter)
    assert await asks(repo) == []
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert out["ask"] is None and out["pr_need"] == "PR #416 is on hold. Nothing for you to do until its label is taken off." and out["waiting_on"] == "source:github"
    assert next(i for i in out["links"] if i["source"] == "github")["merge_state"] == "on_hold"
    assert not any(r.get("no_question") for r in await reads.stalled(repo, now=NOW))
    assert "blocked_needs_input" not in out["flags"]


async def test_a_conflict_on_a_held_pull_request_is_still_a_hold(repo):
    t, p = await world(repo)
    await repo.execute("update items set merge_state = 'conflict' where id = ?", (p,))
    assert await asks(repo) == [] and (await reads.task_detail(repo, key="DEMO-1", now=NOW))["pr_need"] == "PR #416 is on hold. Nothing for you to do until its label is taken off."


async def test_taking_the_label_off_ends_it(repo):
    t, p = await world(repo, json.dumps(["bug"]))
    assert await asks(repo) == ["Look at PR app#416: the board could not read whether it can be merged."]
    await repo.execute("update items set merge_state = 'conflict' where id = ?", (p,))
    assert await asks(repo) == ["OPS-3 is assigned to you. What happens next?"]


async def test_a_second_pull_request_that_is_not_on_hold_still_asks(repo):
    t, _ = await world(repo)
    await mk_item(repo, "acme/app#417", 1, source="github", task_id=t, cat="review", waiting_on="human:owner")
    assert await asks(repo) == ["Look at PR app#417: the board could not read whether it can be merged."]


async def test_a_merged_one_holds_nothing(repo):
    await world(repo, merged=NOW - 5)
    assert "OPS-3 is assigned to you. What happens next?" in await asks(repo)


async def test_words_of_its_own_are_still_asked(repo):
    t, _ = await world(repo, issue="blocked")
    await repo.execute("update items set next_step = 'Which frame colour?' where source = 'paperclip'")
    assert await asks(repo) == ["Which frame colour?"]


async def test_a_question_someone_asks_about_it_is_still_asked(repo):
    from tests.test_merged_questions import ask
    t, _ = await world(repo)
    await ask(repo, "D-1", about=t)
    assert [r["reply_code"] for r in await reads.needs_you(repo, now=NOW)] == ["D-1"]


async def test_it_offers_no_merge(repo):
    t, p = await world(repo)
    task = await repo.first("select * from tasks where id = ?", (t,))
    assert rq.review_of(await rq.task_links(repo, task), task) is None
    await repo.execute("update items set labels = null where id = ?", (p,))
    assert rq.review_of(await rq.task_links(repo, task), task)["pr"] == "github:acme/app#416"
