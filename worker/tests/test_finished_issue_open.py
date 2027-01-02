"""A task whose agent work is finished but whose issue is still open reads Review, not To do (loopboard#132)."""
import pytest

from loopboard import reads
from loopboard.derive import derive_task
from tests.test_reads import H, NOW, mk_epic, mk_item, mk_task
from tests.test_runner_queue import access_app, key_of, owner, queue

FINISHED = "Review: its work is finished, but its issue is still open"
SOME_DONE = "Todo: some linked items are done, but the rest haven't started"
NOT_STARTED = "Todo: linked items haven't started"


def link(source, cat, ext="x#1", **more):
    return {"source": source, "external_id": ext, "status_category": cat, "filing": "epic", "merged_at": None, "live_at": None,
            "waiting_on": "agent:coder", "blocked_reason": None, **more}


ISSUE = link("github-issues", "backlog")
ITEM, CARD, TRACKED = link("orca", "done"), link("kanban", "done"), link("paperclip", "done", "OPS-1")
RUN = link("orca", "done", "x#1/ctx_1")
CLOSED_PR = link("github", "done")


@pytest.mark.parametrize("links, status, reason", [
    ([ITEM, ISSUE], "review", FINISHED),
    ([CARD, ISSUE], "review", FINISHED),
    ([TRACKED, ISSUE], "review", FINISHED),
    ([link("desk", "done", record_kind="work"), ISSUE], "review", FINISHED),  # a source on the gateway
    ([ITEM, RUN, ISSUE, link("github-issues", "todo", "x#2")], "review", FINISHED),
    ([ITEM, CLOSED_PR, ISSUE], "review", FINISHED),
    ([ITEM, link("github", "review", merged_at=1, live_at=2), ISSUE], "review",
     "Review: its pull request is merged, but its issue is still open"),
    # no finished work
    ([ISSUE], "todo", NOT_STARTED),
    ([RUN, ISSUE], "todo", SOME_DONE),
    ([link("desk", "done", record_kind="run"), ISSUE], "todo", SOME_DONE),
    ([CLOSED_PR, ISSUE], "todo", SOME_DONE),
    ([link("asks", "done"), ISSUE], "todo", SOME_DONE),
    ([link("paperclip", "done", "approval:1"), ISSUE], "todo", SOME_DONE),
    ([link("somewhere", "done"), ISSUE], "todo", SOME_DONE),  # a source nobody knows: maybe no agent's work
    ([link("orca", "canceled"), ISSUE], "todo", NOT_STARTED),
    # more than the issue is left
    ([ITEM, ISSUE, link("kanban", "todo")], "todo", SOME_DONE),
    ([ITEM, ISSUE, link("orca", "in_progress", "x#1/ctx_2")], "in_progress", "In progress: a linked item is running"),
    ([ITEM, ISSUE, link("kanban", "blocked")], "in_progress", "In progress: a linked item is blocked"),
    ([ITEM, ISSUE, link("github", "review")], "review", "Review: a linked item is in review"),
    ([ITEM, link("github-issues", "done")], "done", "Done: every linked item is done"),
])
def test_what_a_task_with_an_open_issue_reads(links, status, reason):
    d = derive_task({"id": 1, "status": "todo", "waiting_on": "agent:coder", "done_confirmed_at": None}, links)
    assert (d.status, d.reason, d.asks) == (status, reason, [])


async def finished(repo, *, epic=None, last=NOW):
    """A task made from an issue, with a finished Orca item; the issue is still open."""
    t = await mk_task(repo, epic_id=epic, waiting_on="agent:helper", last=last)
    i = await mk_item(repo, "acme/app#3", epic, "backlog", source="github-issues", task_id=t, last=last)
    await mk_item(repo, "helper#7", epic, "done", source="orca", task_id=t, last=last)
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    return await key_of(repo, t)


async def test_its_page_can_validate_and_confirm_and_the_inbox_asks_nothing(make_app, client_for):
    app, repo = access_app(make_app)
    key = await finished(repo, epic=await mk_epic(repo))
    async with client_for(app) as c:
        t = (await c.get(f"/api/tasks/{key}", headers=owner())).json()
        assert (t["status"], t["reason"], t["ask"], t["waits_on_you"]) == ("review", FINISHED, None, False)
        assert await reads.needs_you(repo, now=NOW) == []
        r = await queue(c, key, {"kind": "validate"})
        assert (r.status_code, r.json()["target"]) == (201, "orca:helper#7")
        assert (await c.post(f"/api/tasks/{key}/confirm-done", json={}, headers=owner())).status_code == 200
        t = (await c.get(f"/api/tasks/{key}", headers=owner())).json()
        assert (t["status"], t["reason"]) == ("done", "Confirmed done by a human")


async def test_its_epic_reads_review_and_it_still_stalls(repo):
    e = await mk_epic(repo)
    key = await finished(repo, epic=e, last=NOW - 60 * 24 * H)
    card = (await reads.epic_detail(repo, key="DEMO-E1", now=NOW))["epic"]
    assert (card["column"], card["stage"], card["next_up"]) == ("review", "ship", None)
    row = next(r for r in await reads.stalled(repo, now=NOW) if r["ref"] == key)
    assert "untouched" not in row and "no_question" not in row
