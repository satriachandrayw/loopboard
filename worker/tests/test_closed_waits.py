"""An open task never waits on the owner because of a closed record alone (loopboard#104)."""
import json

from loopboard import closed_waits, reads
from tests.test_auth import NOW, bearer
from tests.test_ingest import T1, T2, add_token, post
from tests.test_ingest_decisions import ask_item
from tests.test_ingest_orca_decisions import task_events, two_sources
from tests.test_ingest_own_task import orca, task_of
from tests.test_reads import mk_item

T3 = "2026-11-12T11:00:00+07:00"
ASKS = dict(waiting_on="human:owner", status_category="blocked", blocked_reason="needs_input", owner="agent:helper")
CLOSED = dict(waiting_on=None, status_category="done", owner="agent:helper", last_activity_at=T3)
RUN = dict(external_id="helper#1/ctx_a", task_key="DEMO-1", own_task=False)


async def asking(make_app, client_for, *, issue=("backlog", "agent:triage"), **over):
    """DEMO-1, made from a bot's item that asks the owner something; its GitHub issue is open."""
    app, repo, asks, o = await two_sources(make_app, client_for)
    await post(client_for, app, o, [orca(**ASKS | over)], source="orca")
    t = await task_of(repo, "helper#1")
    assert t["waiting_on"] == "human:owner"
    if issue:
        await mk_item(repo, "acme/app#3", None, issue[0], filing="standalone", source="github-issues", waiting_on=issue[1],
                      task_id=t["id"], project_id=t["project_id"])
    return app, repo, asks, o


async def close(client_for, app, o, *more):
    await post(client_for, app, o, [*more, orca(**CLOSED)], source="orca")


async def waiter(repo):
    return (await task_of(repo, "helper#1"))["waiting_on"]


async def cron(repo):
    await closed_waits.settle(repo, now=NOW)


async def test_answered_then_closed_between_two_syncs(make_app, client_for):
    app, repo, asks, o = await asking(make_app, client_for, decision_codes=["D-9"])
    await post(client_for, app, asks, [ask_item("D-9", dec={}, waiting_on="human:owner")])
    await post(client_for, app, o, [orca(**ASKS, decision_codes=["D-9"])], source="orca")
    before = await task_of(repo, "helper#1")
    await repo.execute("update decisions set status = 'answered' where reply_code = 'D-9'")
    await close(client_for, app, o)
    after = await task_of(repo, "helper#1")
    assert after["waiting_on"] == "agent:helper"  # the bot that asked: an untriaged issue names nobody
    assert after["last_activity_at"] == before["last_activity_at"]
    e = (await task_events(repo))[-1]
    assert json.loads(e["payload"]) == {"waiting_on": {"from": "human:owner", "to": "agent:helper"}}
    n = len(await task_events(repo))
    await close(client_for, app, o)
    await cron(repo)
    assert len(await task_events(repo)) == n  # once
    t = await reads.task_detail(repo, key=after["key"], now=NOW, activity_limit=10)
    assert (t["status"], t["waiting_on"], t["waits_on_you"], t["ask"]) == ("review", "agent:helper", False, None)  # its work is finished (loopboard#132)
    assert [r["ref"] for r in await reads.needs_you(repo, now=NOW)] == []


async def test_an_open_record_that_names_someone_wins(make_app, client_for):
    app, repo, _, o = await asking(make_app, client_for, issue=("todo", "agent:coder"))
    await close(client_for, app, o)
    assert await waiter(repo) == "agent:coder"


async def test_closed_with_a_worker_still_open(make_app, client_for):
    app, repo, _, o = await asking(make_app, client_for, issue=("todo", "agent:coder"))
    await close(client_for, app, o, orca(**RUN, status_category="in_progress", owner="agent:other", waiting_on="agent:other",
                                         last_activity_at=T1))
    assert await waiter(repo) == "agent:other"


async def test_a_waiter_set_by_hand_is_kept(make_app, client_for):
    app, repo, _, o = await asking(make_app, client_for)
    key = (await task_of(repo, "helper#1"))["key"]
    w = await add_token(repo, name="hand", scopes="write")
    async with client_for(app) as c:
        for change in ({"waiting_on": "agent:x"}, {"waiting_on": "human:owner", "question": "Look?", "answer_how": "Say yes."}):
            r = await c.patch(f"/api/tasks/{key}", json=change, headers=bearer(w))
            assert r.status_code == 200, r.text
    await repo.execute("update tasks set question = null, answer_how = null")  # so that only the hand-set waiter holds
    await close(client_for, app, o)
    await cron(repo)
    assert await waiter(repo) == "human:owner"


async def test_an_open_question_keeps_him_until_it_is_answered(make_app, client_for):
    app, repo, asks, o = await asking(make_app, client_for)
    await post(client_for, app, asks, [ask_item("D-9", dec={}, waiting_on="human:owner")])
    await post(client_for, app, o, [orca(**ASKS, last_activity_at=T2, decision_codes=["D-9"])], source="orca")
    await close(client_for, app, o)
    await cron(repo)
    t = await reads.task_detail(repo, key=(await task_of(repo, "helper#1"))["key"], now=NOW, activity_limit=10)
    assert (t["waiting_on"], t["waits_on_you"], t["decision_ask"]["reply_code"]) == ("human:owner", True, "D-9")
    # The answer comes after the close: the next run puts the task right.
    await repo.execute("update decisions set status = 'answered' where reply_code = 'D-9'")
    await cron(repo)
    assert await waiter(repo) == "agent:helper"


async def test_a_question_of_the_task_itself_keeps_him(make_app, client_for):
    app, repo, _, o = await asking(make_app, client_for)
    await repo.execute("update tasks set question = 'Which one?', reply_code = 'pick one'")
    await close(client_for, app, o)
    await cron(repo)
    assert await waiter(repo) == "human:owner"


async def test_a_pull_request_that_names_him_keeps_him_and_a_finished_task_is_left(make_app, client_for):
    app, repo, _, o = await asking(make_app, client_for, issue=("review", "human:owner"))
    await close(client_for, app, o)
    await cron(repo)
    assert await waiter(repo) == "human:owner"

    app, repo, _, o = await asking(make_app, client_for, issue=None)
    await close(client_for, app, o)
    await cron(repo)
    assert await waiter(repo) == "human:owner" and await task_events(repo) == []


async def test_the_cron_corrects_a_task_stuck_before_the_rule(make_app, client_for):
    app, repo, _, _ = await asking(make_app, client_for)
    await repo.execute("update items set status_category = 'done', waiting_on = null where external_id = 'helper#1'")
    await cron(repo)
    assert await waiter(repo) == "agent:helper"
    assert (await task_events(repo))[-1]["via"] == "cron"
