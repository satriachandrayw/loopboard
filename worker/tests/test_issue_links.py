"""An Orca item and the one GitHub issue it links share a task (loopboard#49; docs/api.md, `claims`).

The Orca connector claims an issue only when the item links exactly that one and no other item links it, so the Worker
stores one issue per item (`items.issue_ref`). These tests pin both orders of arrival, a link added later, what is left
alone (several issues, an issue on two items, another project, two tasks that already exist), and that the write API
refuses a second task for such an issue.
"""
from loopboard.db import Repo
from loopboard.issue_links import LINKS_SQL
from tests.test_auth import add_token, bearer
from tests.test_ingest import T2, mk_epic, post, row
from tests.test_ingest_issues import issue
from tests.test_ingest_own_task import n_tasks, orca, orca_app, pr, task_ids, task_of
from tests.test_migration_0023 import Logged
from tests.test_reads import mk_task

SRC = "github-issues"
ISSUE = "acme/app#3"
CLAIM = f"{SRC}:{ISSUE}"
UNTRIAGED = dict(own_task=None, task_description=None, status_category="backlog", waiting_on="agent:triage")


async def world(make_app, client_for):
    """`send(source, *items)` posts with that source's own token and returns the counters."""
    app, repo, o = await orca_app(make_app, client_for)
    tokens = {"orca": o, SRC: await add_token(repo, name="iss", scopes="ingest", source=SRC),
              "github": await add_token(repo, name="gh", scopes="ingest", source="github")}

    async def send(source, *items):
        r = await post(client_for, app, tokens[source], list(items), source=source)
        assert r.status_code == 200, r.text
        return r.json()
    return app, repo, send


async def same_task(repo, *exts):
    ids = await task_ids(repo)
    return len({ids[e] for e in exts}) == 1 and ids[exts[0]] is not None


# --- item first ---

async def test_item_first_a_triaged_issue_joins_its_task(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca(claims=[CLAIM]))
    out = await send(SRC, issue())  # asks for a task of its own
    assert (out["own_tasks"], out["linked_task"]) == (0, 1)
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1
    out = await send("orca", orca(claims=[CLAIM]))
    assert (out["own_tasks"], out["claims_filed"], out["claims_elsewhere"], out["updated"]) == (0, 0, 0, 0)


async def test_item_first_an_untriaged_issue_joins_its_task(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca(claims=[CLAIM]))
    await send(SRC, issue(**UNTRIAGED))
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1


async def test_the_link_wins_over_an_epic_key_in_the_issue_title(make_app, client_for):
    _, repo, send = await world(make_app, client_for)  # epic DEMO-E1
    await send("orca", orca(claims=[CLAIM]))
    out = await send(SRC, issue(epic_key="DEMO-E1"))
    assert out["auto_tasks"] == 0 and await same_task(repo, "helper#1", ISSUE)
    out = await send(SRC, issue("acme/app#4", title="For DEMO-E1: export"))  # not linked: as before
    assert out["own_tasks"] + out["auto_tasks"] == 1


async def test_a_task_key_prefix_still_wins(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await send("orca", orca(claims=[CLAIM]))
    await send(SRC, issue(task_key="DEMO-1"))
    assert (await task_of(repo, ISSUE))["key"] == "DEMO-1"


async def test_the_issue_follows_the_item_to_a_merge_survivor(make_app, client_for):
    app, repo, send = await world(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await send("orca", orca(claims=[CLAIM]))  # DEMO-2
    w = await add_token(repo, name="hk", scopes="write")
    async with client_for(app) as c:
        r = await c.post("/api/tasks/DEMO-2/merge", json={"into": "DEMO-1"}, headers=bearer(w))
    assert r.status_code == 200, r.text
    await send(SRC, issue())
    assert (await task_of(repo, ISSUE))["key"] == "DEMO-1"


# --- issue first ---

async def test_issue_first_with_its_own_task_the_item_joins_it(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send(SRC, issue())
    out = await send("orca", orca(claims=[CLAIM]))
    assert (out["own_tasks"], out["linked_task"]) == (0, 1)
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1


async def test_issue_first_untriaged_is_filed_to_the_items_task(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send(SRC, issue(**UNTRIAGED))
    out = await send("orca", orca(claims=[CLAIM]))
    assert (out["own_tasks"], out["claims_filed"]) == (1, 1)
    assert await same_task(repo, "helper#1", ISSUE)


async def test_the_item_joins_the_issues_task_whatever_its_pull_request_is_on(make_app, client_for):
    """An unfiled pull request does not stop the join (it is filed there too), nor one on another task."""
    _, repo, send = await world(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await send("github", pr(), pr("acme/app#8", task_key="DEMO-1"))
    await send(SRC, issue())
    out = await send("orca", orca(claims=[CLAIM, "github:acme/app#7", "github:acme/app#8"]))
    assert (out["own_tasks"], out["claims_filed"], out["claims_elsewhere"]) == (0, 1, 1)
    assert await same_task(repo, "helper#1", ISSUE, "acme/app#7")


async def test_an_unfiled_issue_does_not_stop_the_join_to_the_pull_requests_task(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await send("github", pr(task_key="DEMO-1"))
    await send(SRC, issue(**UNTRIAGED))
    out = await send("orca", orca(claims=[CLAIM, "github:acme/app#7"]))
    assert (out["own_tasks"], out["claims_filed"]) == (0, 1)
    assert (await task_of(repo, "helper#1"))["key"] == (await task_of(repo, ISSUE))["key"] == "DEMO-1"


# --- the link is added or taken off later ---

async def test_a_link_added_later_files_the_issue_to_the_items_task(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca())
    await send(SRC, issue(**UNTRIAGED))
    out = await send("orca", orca(claims=[CLAIM], last_activity_at=T2))
    assert out["claims_filed"] == 1 and await same_task(repo, "helper#1", ISSUE)


async def test_a_link_added_later_holds_for_an_issue_that_arrives_after_it(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca())
    await send("orca", orca(claims=[CLAIM], last_activity_at=T2))
    await send(SRC, issue())
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1


async def test_two_tasks_that_exist_already_are_not_merged(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca())
    await send(SRC, issue())
    before = await task_ids(repo)
    out = await send("orca", orca(claims=[CLAIM], last_activity_at=T2))
    assert (out["claims_filed"], out["claims_elsewhere"]) == (0, 1)
    await send(SRC, issue(last_activity_at=T2))
    assert await task_ids(repo) == before and await n_tasks(repo) == 2


async def test_a_link_taken_off_is_forgotten(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca(claims=[CLAIM]))
    assert (await row(repo, "helper#1"))["issue_ref"] == ISSUE
    n = (await repo.first("select count(*) n from events"))["n"]
    await send("orca", orca())
    assert (await row(repo, "helper#1"))["issue_ref"] is None
    assert (await repo.first("select count(*) n from events"))["n"] == n  # the link is no activity
    out = await send(SRC, issue())
    assert out["own_tasks"] == 1 and not await same_task(repo, "helper#1", ISSUE)


# --- left alone ---

async def test_an_item_with_several_issues_claims_none(make_app, client_for):
    """The connector sends no issue claim for an umbrella item, so each issue gets its own task."""
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca())
    out = await send(SRC, issue(), issue("acme/app#4"))
    assert out["own_tasks"] == 2 and await n_tasks(repo) == 3


async def test_an_issue_two_stored_items_claim_joins_neither(make_app, client_for):
    """The connector stops claiming a shared issue; a row it no longer sends (closed long ago) may still name it."""
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca(claims=[CLAIM]), orca("helper#2", claims=[CLAIM]))
    out = await send(SRC, issue())
    assert out["own_tasks"] == 1 and await n_tasks(repo) == 3


async def test_nothing_joins_across_projects(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await send("orca", orca(claims=[CLAIM]))
    out = await send(SRC, issue(project_key="OTHER"))
    assert out["own_tasks"] == 1 and not await same_task(repo, "helper#1", ISSUE)
    await send(SRC, issue("acme/app#4", project_key="OTHER"))
    out = await send("orca", orca("helper#2", claims=[f"{SRC}:acme/app#4"]))
    assert out["own_tasks"] == 1 and not await same_task(repo, "helper#2", "acme/app#4")


async def test_a_canceled_task_takes_no_issue(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca(claims=[CLAIM]))
    await repo.execute("update tasks set status = 'canceled'")
    assert (await send(SRC, issue()))["own_tasks"] == 1


async def test_other_sources_store_no_issue(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await send("github", pr(claims=[CLAIM]))
    assert (await row(repo, "acme/app#7"))["issue_ref"] is None


# --- the filing guard ---

async def linked_item(make_app, client_for, **over):
    """An Orca item on DEMO-2 that links an issue stored unfiled, with DEMO-1 beside it: what the board looks like
    when a person or an agent files the issue before the next sync does."""
    app, repo, send = await world(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await send(SRC, issue(**{**UNTRIAGED, **over}))
    await send("orca", orca(claims=[CLAIM]))  # DEMO-2
    await repo.execute("update items set task_id = null, epic_id = null, filing = 'unfiled' where external_id = ?",
                       (ISSUE,))
    h = bearer(await add_token(repo, name="hk", scopes="write"))
    iid = (await row(repo, ISSUE))["id"]

    async def call(path, body):
        async with client_for(app) as c:
            return await c.post(path.format(iid=iid), json=body, headers=h)
    return repo, iid, call


TASK = dict(summary="Export", description="d", done_when="w", owner="hermes", waiting_on="agent:hermes")
REFUSED = ("Orca item helper#1 already links issue acme/app#3 and is on task DEMO-2: link the issue to DEMO-2, or take "
           "the link off the Orca item first")


async def test_a_second_task_for_the_issue_is_refused(make_app, client_for):
    repo, iid, call = await linked_item(make_app, client_for)
    events = (await repo.first("select count(*) n from events"))["n"]
    for path, body in (("/api/projects/DEMO/tasks", {**TASK, "item_id": iid}),
                       ("/api/items/{iid}/filing", {"filing": "epic", "epic_key": "DEMO-E1"}),
                       ("/api/items/{iid}/filing", {"filing": "standalone"}),
                       ("/api/items/{iid}/link", {"task_key": "DEMO-1"})):
        r = await call(path, body)
        assert (r.status_code, r.json()["detail"]) == (409, REFUSED), path
    assert await n_tasks(repo) == 2 and (await row(repo, ISSUE))["filing"] == "unfiled"
    assert (await repo.first("select count(*) n from events"))["n"] == events


async def test_linking_the_issue_to_the_items_task_and_other_filing_still_work(make_app, client_for):
    repo, iid, call = await linked_item(make_app, client_for)
    assert (await call("/api/items/{iid}/filing", {"filing": "ignored"})).status_code == 200
    assert (await call("/api/items/{iid}/link", {"task_key": "DEMO-2"})).status_code == 200
    assert await same_task(repo, "helper#1", ISSUE)
    # Filed under an epic now, the shared task moves there: no second task.
    assert (await call("/api/items/{iid}/filing", {"filing": "epic", "epic_key": "DEMO-E1"})).status_code == 200
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 2
    assert (await call("/api/projects/DEMO/tasks", TASK)).status_code == 201  # a task that names no issue


async def test_the_guard_lets_an_issue_of_another_project_be_filed(make_app, client_for):
    repo, iid, call = await linked_item(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await repo.execute("update items set project_id = (select id from projects where key = 'OTHER') where id = ?", (iid,))
    r = await call("/api/items/{iid}/filing", {"filing": "epic", "epic_key": "OTHER-E1"})
    assert r.status_code == 200, r.text


async def test_the_guard_leaves_an_issue_nobody_links(make_app, client_for):
    repo, iid, call = await linked_item(make_app, client_for)
    await repo.execute("update items set issue_ref = null")
    assert (await call("/api/items/{iid}/link", {"task_key": "DEMO-1"})).status_code == 200


# --- cost ---

async def test_the_link_lookup_reads_one_index():
    db = Logged()
    db.apply_migrations()
    p = " | ".join(r["detail"] for r in db._conn.execute("explain query plan " + LINKS_SQL, ("[]",)))
    assert "SEARCH o USING INDEX items_issue_ref (issue_ref=?)" in p and "SCAN o" not in p, p


async def test_0026_keeps_rows():
    db = Logged()
    db.apply_migrations(upto="0025_task_reply_code_index.sql")
    repo = Repo(db)
    await mk_epic(repo)
    await mk_task(repo, epic_id=1)
    await repo.execute("insert into items(source, external_id, title, status_category, waiting_on, filing, "
                       "last_activity_at, created_at, updated_at) "
                       "values ('orca', 'helper#1', 'A', 'todo', 'agent:a', 'unfiled', 1, 1, 1)")
    before = {t: await repo.query(f"select * from {t}") for t in ("projects", "epics", "tasks", "items", "events")}
    db.apply_migrations(upto="0026_item_issue_ref.sql")
    after = {t: await repo.query(f"select * from {t}") for t in before}
    assert [r.pop("issue_ref") for r in after["items"]] == [None]
    assert after == before
