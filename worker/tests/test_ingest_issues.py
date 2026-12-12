"""GitHub issues ingest as their own source, `github-issues` (docs/design-lifecycle-connectors.md, Part 3).

No Worker change is expected: issues reuse the own-task, claims and join rules of Parts 1-2. These tests
pin that an issue never reads as a PR, and that an issue and the PR that closes it end up on one task.
"""
from tests.test_auth import add_token, bearer
from tests.test_ingest import T2, item, mk_epic, post, row, setup
from tests.test_ingest_own_task import n_tasks, task_ids, task_of
from tests.test_reads import mk_task

SRC = "github-issues"


def issue(ext="acme/app#3", **over):
    d = dict(external_id=ext, title="Export fails", url="https://github.com/acme/app/issues/3",
             project_key="DEMO", status_category="todo", waiting_on="human:owner", own_task=True,
             task_description="Created from https://github.com/acme/app/issues/3")
    d.update(over)
    return item(**d)


def pr(ext="acme/app#7", **over):
    d = dict(external_id=ext, title="fix: export", project_key="DEMO", status_category="review",
             waiting_on="human:owner")
    d.update(over)
    return item(**d)


async def issues_app(make_app, client_for):
    app, repo, iss = await setup(make_app, client_for, source=SRC)
    await mk_epic(repo)  # project DEMO
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    read = await add_token(repo, name="reader", scopes="read")
    return app, repo, iss, gh, read


async def get(client_for, app, read, path):
    async with client_for(app) as c:
        r = await c.get(path, headers=bearer(read))
    assert r.status_code == 200, r.text
    return r.json()


async def test_issue_task_gets_no_merge_row(make_app, client_for):
    app, repo, iss, _, read = await issues_app(make_app, client_for)
    r = await post(client_for, app, iss, [issue()], source=SRC)
    assert r.status_code == 200, r.text
    assert r.json()["own_tasks"] == 1
    task = await task_of(repo, "acme/app#3")
    assert task["waiting_on"] == "human:owner"
    needs = await get(client_for, app, read, "/api/needs-you")
    rows = needs["rows"] if isinstance(needs, dict) else needs
    assert not [x for x in rows if "Merge PR" in (x.get("question") or "")]
    assert [x for x in rows if x.get("key") == task["key"] or x.get("task_key") == task["key"]] == []
    detail = await get(client_for, app, read, f"/api/tasks/{task['key']}")
    assert set(detail["links_summary"]) == {SRC}
    assert detail["links_summary"][SRC]["state"] == "todo"  # an open issue is not an "open" PR
    (link,) = detail["links"]
    assert (link["source"], link["category"]) == (SRC, "todo")


async def test_issue_and_pr_one_task_issue_first(make_app, client_for):
    app, repo, iss, gh, _ = await issues_app(make_app, client_for)
    payload = [issue(claims=["github:acme/app#7"])]
    r = await post(client_for, app, iss, payload, source=SRC)
    assert (r.json()["own_tasks"], r.json()["claims_filed"]) == (1, 0)
    await post(client_for, app, gh, [pr()], source="github")  # the PR arrives unfiled
    r = await post(client_for, app, iss, payload, source=SRC)  # the next sync re-sends the issue
    assert r.json()["claims_filed"] == 1
    ids = await task_ids(repo)
    assert ids["acme/app#7"] == ids["acme/app#3"] is not None
    assert await n_tasks(repo) == 1


async def test_issue_and_pr_one_task_pr_first_unfiled(make_app, client_for):
    app, repo, iss, gh, _ = await issues_app(make_app, client_for)
    await post(client_for, app, gh, [pr()], source="github")
    r = await post(client_for, app, iss, [issue(claims=["github:acme/app#7"])], source=SRC)
    assert (r.json()["own_tasks"], r.json()["claims_filed"]) == (1, 1)
    ids = await task_ids(repo)
    assert ids["acme/app#7"] == ids["acme/app#3"] is not None
    assert await n_tasks(repo) == 1


async def test_issue_joins_the_task_its_closing_pr_is_on(make_app, client_for):
    app, repo, iss, gh, _ = await issues_app(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, gh, [pr(title="fix(DEMO-1): export")], source="github")
    assert (await task_of(repo, "acme/app#7"))["key"] == "DEMO-1"
    r = await post(client_for, app, iss, [issue(claims=["github:acme/app#7"])], source=SRC)
    assert (r.json()["own_tasks"], r.json()["linked_task"]) == (0, 1)
    assert (await task_of(repo, "acme/app#3"))["key"] == "DEMO-1"
    assert await n_tasks(repo) == 1


async def test_untriaged_issue_stays_unfiled(make_app, client_for):
    app, repo, iss, _, read = await issues_app(make_app, client_for)
    r = await post(client_for, app, iss, [issue(own_task=None, task_description=None,
                                                status_category="backlog")], source=SRC)
    assert r.json()["own_tasks"] == 0 and await n_tasks(repo) == 0
    assert (await row(repo, "acme/app#3"))["filing"] == "unfiled"
    unfiled = await get(client_for, app, read, "/api/unfiled")
    assert [(u["source"], u["external_id"]) for u in unfiled] == [(SRC, "acme/app#3")]
    # Triaged later (a label or an assignee): the next sync files it to a task of its own.
    r = await post(client_for, app, iss, [issue(last_activity_at=T2)], source=SRC)
    assert r.json()["own_tasks"] == 1
    assert (await row(repo, "acme/app#3"))["filing"] == "standalone"
