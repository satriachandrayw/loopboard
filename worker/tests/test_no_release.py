"""A merged pull request that changes only docs or tests has nothing to release (GitHub issue #46): it reads live at
its merge, so its task leaves Review by the rule every link follows, and says why. Code, a mix with code, or an
unknown file list keep today's rule (live once a live branch has the merge commit)."""
import json

from tests.test_auth import add_token, bearer
from tests.test_ingest import NOW, T1, T2, mk_epic, post, setup
from tests.test_reads import mk_task

MERGED = "2026-11-12T08:00:00+07:00"


def pr(n="1", scope=None, merged=True, at=T1, task="DEMO-1", **over):
    d = {"external_id": f"o/app#{n}", "title": f"PR {n}", "status_category": "review",
         "raw_status": "merged" if merged else "open", "waiting_on": "human:owner", "project_key": "DEMO",
         "task_key": task, "last_activity_at": at}
    if merged:
        d["merged_at"] = MERGED
    if scope is not None:
        d["change_scope"] = scope
    d.update(over)
    return d


async def board(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="github")
    await mk_epic(repo)
    await mk_task(repo, epic_id=1, summary="Docs task")   # DEMO-1
    await mk_task(repo, epic_id=1, summary="Other task")  # DEMO-2
    return app, repo, t


async def task(client_for, app, repo, key="DEMO-1"):
    n = (await repo.first("select count(*) as n from api_tokens"))["n"]
    rt = bearer(await add_token(repo, name=f"ro{n}", scopes="read"))
    async with client_for(app) as c:
        return (await c.get(f"/api/tasks/{key}", headers=rt)).json()


async def test_a_merged_docs_only_pull_request_finishes_its_task(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    r = await post(client_for, app, t, [pr(scope="docs")], source="github")
    assert r.status_code == 200, r.text
    item = await repo.first("select merged_at, live_at, change_scope from items")
    assert item["live_at"] == item["merged_at"] and item["change_scope"] == "docs"
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("done", "Done: its pull request only changes docs, so nothing waits "
                                                      "for a release")
    assert "merged_not_live" not in got["flags"]
    ev = await repo.first("select payload from events where kind = 'item.created'")
    assert json.loads(ev["payload"])["change_scope"] == "docs"


async def test_a_pull_request_merged_later_records_why_in_its_update(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr(scope="docs", merged=False)], source="github")
    assert (await repo.first("select live_at from items"))["live_at"] is None  # open: nothing is live
    assert (await task(client_for, app, repo))["status"] == "review"
    await post(client_for, app, t, [pr(scope="docs", at=T2)], source="github")
    ev = json.loads((await repo.first("select payload from events where kind = 'item.updated'"))["payload"])
    assert ev["live_at"]["to"] == ev["merged_at"]["to"] and ev["raw_status"] == {"from": "open", "to": "merged"}
    assert (await task(client_for, app, repo))["status"] == "done"


async def test_a_merged_test_only_pull_request_finishes_its_task(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr(scope="tests")], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("done", "Done: its pull request only changes tests, so nothing waits "
                                                      "for a release")


async def test_docs_and_tests_together_have_nothing_to_release(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr(scope="docs_tests")], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("done", "Done: its pull request only changes docs and tests, so "
                                                      "nothing waits for a release")


async def test_a_pull_request_that_touches_code_waits_for_the_release(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr(scope="code")], source="github")
    assert (await repo.first("select live_at from items"))["live_at"] is None
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("review", "Review: a linked PR is merged but not live yet")


async def test_an_unknown_file_list_keeps_todays_rule(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr()], source="github")
    assert (await repo.first("select live_at, change_scope from items")) == {"live_at": None, "change_scope": None}
    assert (await task(client_for, app, repo))["status"] == "review"
    # a later sync without the field keeps a stored scope, and one with it applies it
    await post(client_for, app, t, [pr(scope="docs", at=T2)], source="github")
    assert (await task(client_for, app, repo))["status"] == "done"


async def test_a_task_with_another_open_link_stays_open(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr("1", scope="docs"), pr("2", merged=False)], source="github")
    got = await task(client_for, app, repo)
    assert got["status"] == "review"
    # a second docs-only pull request finishing too: both are done, the reason says pull requests
    await post(client_for, app, t, [pr("2", scope="tests", at=T2)], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("done", "Done: its pull requests only change docs and tests, so "
                                                      "nothing waits for a release")


async def test_a_code_pull_request_beside_a_docs_one_keeps_the_task_waiting(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr("1", scope="docs"), pr("2", scope="code")], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("review", "Review: a linked PR is merged but not live yet")
    # once the code one is live, the task is done the usual way
    await post(client_for, app, t, [pr("2", scope="code", at=T2, live_at=T2)], source="github")
    assert (await task(client_for, app, repo))["reason"] == "Done: every linked item is done"


async def test_a_later_release_keeps_the_task_done(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [pr(scope="docs")], source="github")
    await post(client_for, app, t, [pr(scope="docs", at=T2, live_at=T2)], source="github")
    assert (await task(client_for, app, repo))["status"] == "done"
    assert NOW  # the board clock is fixed; the times above are the source's


# --- Its pull requests are in, its issue is still open (#46, before switching on) ---

def issue(n="77", open_=True, at=T1, task="DEMO-1"):
    return {"external_id": f"o/app#{n}", "title": f"Issue {n}", "status_category": "todo" if open_ else "done",
            "raw_status": "open" if open_ else "closed", "waiting_on": "agent:coder", "project_key": "DEMO",
            "task_key": task, "last_activity_at": at}


async def issues_token(repo):
    return await add_token(repo, name="issues", scopes="ingest", source="github-issues")


ISSUE_OPEN = "Review: its pull request is merged, but its issue is still open"


async def test_a_docs_only_merge_with_its_issue_open_stays_in_review(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    ti = await issues_token(repo)
    await post(client_for, app, ti, [issue()], source="github-issues")
    await post(client_for, app, t, [pr(scope="docs")], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("review", ISSUE_OPEN)
    assert "blocked_needs_input" not in got["flags"]  # nothing new asked of him
    rt = bearer(await add_token(repo, name="ny", scopes="read"))
    async with client_for(app) as c:
        ny = (await c.get("/api/needs-you", headers=rt)).json()
    assert "DEMO-1" not in json.dumps(ny)
    # the issue closed at the source: done, for the docs-only reason
    await post(client_for, app, ti, [issue(open_=False, at=T2)], source="github-issues")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("done", "Done: its pull request only changes docs, so nothing waits "
                                                      "for a release")


async def test_a_live_code_pull_request_with_its_issue_open_stays_in_review(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    ti = await issues_token(repo)
    await post(client_for, app, ti, [issue()], source="github-issues")
    await post(client_for, app, t, [pr(scope="code", live_at=T1)], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("review", ISSUE_OPEN)
    await post(client_for, app, ti, [issue(open_=False, at=T2)], source="github-issues")
    assert (await task(client_for, app, repo))["reason"] == "Done: every linked item is done"


async def test_an_open_issue_beside_work_not_finished_keeps_todays_reading(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    ti = await issues_token(repo)
    await post(client_for, app, ti, [issue()], source="github-issues")
    # no pull request merged yet: the issue alone is work not started
    assert (await task(client_for, app, repo))["reason"] == "Todo: linked items haven't started"
    # a merged PR that is not live yet still reads as waiting for its release, not for the issue
    await post(client_for, app, t, [pr(scope="code")], source="github")
    assert (await task(client_for, app, repo))["reason"] == "Review: a linked PR is merged but not live yet"
    # two finished PRs: the plural
    await post(client_for, app, t, [pr("1", scope="docs", at=T2), pr("2", scope="tests", at=T2)], source="github")
    got = await task(client_for, app, repo)
    assert (got["status"], got["reason"]) == ("review", "Review: its pull requests are merged, but its issue is "
                                                        "still open")


async def test_an_open_card_beside_the_merged_pull_request_is_still_work_to_do(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    tk = await add_token(repo, name="kb", scopes="ingest", source="kanban")
    await post(client_for, app, t, [pr(scope="docs")], source="github")
    await post(client_for, app, tk, [{"external_id": "t_1", "title": "Next step", "status_category": "todo",
                                      "waiting_on": "agent:coder", "task_key": "DEMO-1", "last_activity_at": T1}])
    assert (await task(client_for, app, repo))["reason"] == "Todo: some linked items are done, but the rest haven't started"
