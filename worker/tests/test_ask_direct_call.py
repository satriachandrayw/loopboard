"""The contract a direct call relies on (issue #35): the plugin may send one ask to /api/ingest the moment it is
registered, with the asks connector's own token and item, and the sync that follows sends the whole export.

One ask alone creates it and touches no other ask (ingest never closes what a batch leaves out); the full batch
after it changes nothing for that ask (no update, no new decision event); sent twice, nothing changes.
"""
from loopboard import reads
from tests.test_ingest import T1, post, setup
from tests.test_ingest_decisions import ask_item, decision, devents, seed_project

SRC = "hermes-asks"


def one(code, **over):
    return ask_item(code, question=f"Approve {code}?", external_id=code, last_activity_at=T1,
                    waiting_on="human:owner", dec={"status": "open", "task": "DEMO-1"}, **over)


async def test_one_ask_alone_then_the_full_sync_changes_nothing(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source=SRC)
    await seed_project(repo)
    assert (await post(client_for, app, t, [one("D-1")], source=SRC)).status_code == 200
    # The direct call: only the new ask.
    r = (await post(client_for, app, t, [one("D-2")], source=SRC)).json()
    assert (r["created"], r["decisions_created"]) == (1, 1)
    assert (await decision(repo, "D-1"))["status"] == "open"  # the ask it left out is untouched
    events = len(await devents(repo))
    # The sync that follows: the whole export, the new ask in it.
    r = (await post(client_for, app, t, [one("D-1"), one("D-2")], source=SRC)).json()
    assert (r["created"], r["updated"], r["decisions_created"], r["decisions_updated"]) == (0, 0, 0, 0)
    assert len(await devents(repo)) == events
    # The same call twice (a retry) changes nothing either.
    r = (await post(client_for, app, t, [one("D-2")], source=SRC)).json()
    assert (r["created"], r["updated"], r["decisions_updated"]) == (0, 0, 0)
    d = await decision(repo, "D-2")
    assert (d["status"], d["question"], d["task_id"] is not None) == ("open", "Approve D-2?", True)


async def test_a_close_with_no_decision_closes_the_task_of_an_ask_answered_on_the_board(make_app, client_for):
    """Issue #69: the board has the answer, so the source sends only the ask's own close. Its task reads done from
    then on (its link was the only open thing), and the decision keeps the board's answer."""
    app, repo, t = await setup(make_app, client_for, source=SRC)
    await seed_project(repo)
    await post(client_for, app, t, [one("D-1")], source=SRC)
    # Answered on the board: the decision and its task close there, the ask's item waits for its source.
    await repo.execute("update decisions set status = 'answered', answer = 'a) yes', answered_via = 'loopboard'")
    await repo.execute("update tasks set status = 'done', done_confirmed_at = 1 where reply_code = 'D-1'")

    async def status():
        return next(r["derived"].status for r in await reads.load_tasks(repo) if r["task"]["reply_code"] == "D-1")

    assert await status() == "todo"
    before, events = await decision(repo, "D-1"), await devents(repo)
    close = {**one("D-1"), "status_category": "done", "raw_status": "answered", "waiting_on": None}
    del close["decision"]
    r = await post(client_for, app, t, [close], source=SRC)
    assert r.status_code == 200 and r.json()["updated"] == 1
    assert await status() == "done"
    assert (await decision(repo, "D-1"), await devents(repo)) == (before, events)
