"""An Orca item and the one GitHub issue it links share a task (loopboard#49, #70; docs/api.md, `claims`).

The Orca connector claims an issue only when the item links exactly that one and no other item links it, so the Worker
stores one issue per item (`items.issue_ref`). These tests pin both orders of arrival (an item whose issue the board has
not seen waits for it, at most 45 minutes), two projects, the task page an item links (it arrives as `task_key`), a link
added later, what is left alone (several issues, an issue on two items, two tasks that already exist), and that the
write API refuses a second task for such an issue.
"""
import pytest

from loopboard import autofile
from loopboard.db import Repo
from loopboard.ingest import ingest_items
from loopboard.issue_links import ISSUE_WAIT_SECONDS, LINKS_SQL
from loopboard.model import ItemIn
from tests.test_decision_asked_in import CHAT, worker
from tests.test_auth import add_token, bearer
from tests.test_ingest import NOW, T2, mk_epic, post, row
from tests.test_ingest_decisions import ask_item, decision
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

async def test_item_first_waits_for_its_issue_and_joins_the_issues_task(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    assert (await send("orca", orca(claims=[CLAIM])))["own_tasks"] == 0
    assert (await row(repo, "helper#1"))["filing"] == "unfiled" and await n_tasks(repo) == 0
    assert (await send(SRC, issue()))["own_tasks"] == 1  # asks for a task of its own
    assert (await send("orca", orca(claims=[CLAIM])))["linked_task"] == 1
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1
    out = await send("orca", orca(claims=[CLAIM]))
    assert (out["own_tasks"], out["claims_filed"], out["claims_elsewhere"], out["updated"]) == (0, 0, 0, 0)


async def test_item_first_an_untriaged_issue_is_filed_to_the_items_task(make_app, client_for):
    """The issue asks for no task, so the item stops waiting and makes it."""
    _, repo, send = await world(make_app, client_for)
    await send("orca", orca(claims=[CLAIM]))
    await send(SRC, issue(**UNTRIAGED))
    out = await send("orca", orca(claims=[CLAIM]))
    assert (out["own_tasks"], out["claims_filed"]) == (1, 1)
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1


async def epic_of(repo, ext):
    r = await repo.first("select e.key from items i join epics e on e.id = i.epic_id where i.external_id = ?", (ext,))
    return r and r["key"]


async def test_the_epic_key_in_the_issue_title_files_both_whichever_comes_first(make_app, client_for):
    for first in ("item", "issue"):
        _, repo, send = await world(make_app, client_for)  # epic DEMO-E1
        if first == "item":
            await send("orca", orca(claims=[CLAIM]))
        await send(SRC, issue(epic_key="DEMO-E1"))
        await send("orca", orca(claims=[CLAIM]))
        assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1, first
        assert await epic_of(repo, "helper#1") == await epic_of(repo, ISSUE) == "DEMO-E1", first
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
    await send("orca", orca())  # DEMO-2
    await send("orca", orca(claims=[CLAIM], last_activity_at=T2))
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
    await send("orca", orca())  # its own task
    await send("orca", orca(claims=[CLAIM]))
    assert (await row(repo, "helper#1"))["issue_ref"] == ISSUE
    n = (await repo.first("select count(*) n from events"))["n"]
    await send("orca", orca())
    assert (await row(repo, "helper#1"))["issue_ref"] is None
    assert (await repo.first("select count(*) n from events"))["n"] == n  # the link is no activity
    out = await send(SRC, issue())
    assert out["own_tasks"] == 1 and not await same_task(repo, "helper#1", ISSUE)


async def test_a_new_link_to_a_new_issue_keeps_the_items_task_in_its_project(make_app, client_for):
    """The item has a task already, so the issue comes to it, whatever project or epic the issue's title names."""
    _, repo, send = await two_projects(make_app, client_for)
    await send("orca", orca())  # DEMO-1
    await send("orca", orca(claims=[CLAIM], last_activity_at=T2))
    out = await send(SRC, issue(epic_key="OTHER-E1"))
    assert (out["auto_tasks"], out["linked_task"]) == (0, 1)
    assert (await task_of(repo, ISSUE))["key"] == (await task_of(repo, "helper#1"))["key"] == "DEMO-1"


# --- two projects (#70): the issue's key names another project than its repo's ---

WORKER, PR = "helper#1/ctx_a1", "acme/app#7"
CLAIMS = [CLAIM, f"github:{PR}", f"orca:{WORKER}"]


async def two_projects(make_app, client_for):
    app, repo, send = await world(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    return app, repo, send


async def test_item_and_issue_share_a_task_across_projects_in_both_orders(make_app, client_for):
    """The task is the issue's, in the project and epic its key names. The item's worker and pull request, sent in the
    item's own project, come along."""
    for first in ("item", "issue"):
        _, repo, send = await two_projects(make_app, client_for)
        await send("github", pr())
        if first == "item":
            await send("orca", worker(WORKER), orca(claims=CLAIMS))
            assert await n_tasks(repo) == 0
        await send(SRC, issue(epic_key="OTHER-E1"))
        await send("orca", worker(WORKER), orca(claims=CLAIMS))
        await send("orca", worker(WORKER), orca(claims=CLAIMS))
        assert await same_task(repo, "helper#1", ISSUE, WORKER, PR) and await n_tasks(repo) == 1, first
        assert (await task_of(repo, "helper#1"))["key"] == "OTHER-1", first
        assert {await epic_of(repo, x) for x in ("helper#1", ISSUE, WORKER, PR)} == {"OTHER-E1"}, first
        out = await send("orca", worker(WORKER), orca(claims=CLAIMS))
        assert (out["updated"], out["claims_filed"], out["claims_elsewhere"]) == (0, 0, 0), first


async def test_an_untriaged_issue_of_another_project_is_filed_to_the_items_task(make_app, client_for):
    _, repo, send = await two_projects(make_app, client_for)
    await send(SRC, issue(project_key="OTHER", **UNTRIAGED))
    out = await send("orca", orca(claims=[CLAIM]))
    assert (out["own_tasks"], out["claims_filed"]) == (1, 1)
    assert (await task_of(repo, ISSUE))["key"] == "DEMO-1" and await n_tasks(repo) == 1


async def test_only_the_items_own_pull_requests_and_workers_come_along(make_app, client_for):
    """One of a third project stays where it is, and so does a card a pull request claims from its own project."""
    _, repo, send = await two_projects(make_app, client_for)
    await mk_epic(repo, "THIRD-E1", "THIRD")
    await send(SRC, issue(epic_key="OTHER-E1"))
    await send("github", pr(project_key="THIRD"))
    await send("orca", orca(claims=[CLAIM, f"github:{PR}"]))
    out = await send("orca", orca(claims=[CLAIM, f"github:{PR}"]))
    assert out["claims_filed"] == 0 and (await row(repo, PR))["filing"] == "unfiled"
    await send(SRC, issue("acme/app#4", **UNTRIAGED))
    await send("github", pr("acme/app#8", task_key="OTHER-1", claims=[f"{SRC}:acme/app#4"]))
    assert (await row(repo, "acme/app#4"))["filing"] == "unfiled"


# --- the task page an item links (#70): the connector sends its key as `task_key` ---

async def test_an_item_that_names_a_task_with_no_issue_joins_it_in_any_project(make_app, client_for):
    _, repo, send = await two_projects(make_app, client_for)
    await mk_task(repo, epic_id=2)  # OTHER-1, no link
    for _ in range(2):
        await send("orca", worker(WORKER), orca(task_key="OTHER-1", claims=[f"orca:{WORKER}"]))
    assert await n_tasks(repo) == 1 and await same_task(repo, "helper#1", WORKER)
    assert (await task_of(repo, "helper#1"))["key"] == "OTHER-1"


async def test_the_named_task_takes_the_items_new_issue_in_both_orders(make_app, client_for):
    for first in ("item", "issue"):
        _, repo, send = await two_projects(make_app, client_for)
        await mk_task(repo, epic_id=2)  # OTHER-1
        steps = [("orca", orca(task_key="OTHER-1", claims=[CLAIM])), (SRC, issue(**UNTRIAGED))]
        for source, it in (steps if first == "item" else steps[::-1]):
            await send(source, it)
        await send("orca", orca(task_key="OTHER-1", claims=[CLAIM]))
        assert (await task_of(repo, ISSUE))["key"] == (await task_of(repo, "helper#1"))["key"] == "OTHER-1", first
        assert await n_tasks(repo) == 1, first


async def test_a_task_named_after_the_item_has_one_changes_nothing(make_app, client_for):
    _, repo, send = await world(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await send("orca", orca())  # DEMO-2
    await send("orca", orca(task_key="DEMO-1", last_activity_at=T2))
    assert (await task_of(repo, "helper#1"))["key"] == "DEMO-2" and await n_tasks(repo) == 2


# --- the wait for an issue the board has not seen (#70) ---

async def sync(repo, source, now, *items):
    return await ingest_items(repo, source=source, items=[ItemIn(**i) for i in items], actor="t", via="ingest", now=now)


async def test_the_wait_for_an_issue_ends_after_45_minutes(repo):
    assert ISSUE_WAIT_SECONDS == 45 * 60
    await mk_epic(repo)
    for minutes in (0, 5, 44.99):
        out = await sync(repo, "orca", NOW + int(minutes * 60), orca(claims=[CLAIM]))
        assert out["own_tasks"] == 0 and (await row(repo, "helper#1"))["filing"] == "unfiled", minutes
    out = await sync(repo, "orca", NOW + ISSUE_WAIT_SECONDS, orca(claims=[CLAIM]))
    assert out["own_tasks"] == 1 and await n_tasks(repo) == 1
    # The issue comes after all: it goes to the item's task.
    await sync(repo, SRC, NOW + 2 * ISSUE_WAIT_SECONDS, issue(epic_key="DEMO-E1"))
    assert await same_task(repo, "helper#1", ISSUE) and await n_tasks(repo) == 1


async def test_an_item_that_names_its_task_or_epic_or_no_issue_never_waits(repo):
    await mk_epic(repo)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await sync(repo, "orca", NOW, orca("helper#1", task_key="DEMO-1", claims=[CLAIM]),
               orca("helper#2", epic_key="DEMO-E1", claims=[f"{SRC}:acme/app#4"]), orca("helper#3"),
               orca("helper#4", claims=["github:acme/app#7"]))
    assert None not in (await task_ids(repo)).values() and await n_tasks(repo) == 4


async def test_a_decision_asked_while_the_item_waits_links_once_it_has_a_task(repo):
    """Asked in the item's own chat: open on the board at once, on the shared task from the item's next sync."""
    await mk_epic(repo)
    mine = orca(claims=[CLAIM], own_chat=CHAT)
    await sync(repo, "orca", NOW, mine)
    born = {"asked_in": {"kind": "orca_chat", "name": "x", "ref": CHAT}}
    await sync(repo, "hermes-asks", NOW + 60, ask_item("c-1", project_key="DEMO", dec=born))
    await sync(repo, "orca", NOW + 300, mine)
    d = await decision(repo, "c-1")
    assert (d["status"], d["task_id"]) == ("open", None)
    await sync(repo, SRC, NOW + 600, issue(epic_key="DEMO-E1"))
    await sync(repo, "orca", NOW + 900, mine)
    assert (await decision(repo, "c-1"))["task_id"] == (await row(repo, ISSUE))["task_id"] is not None


LOOK_ALIKE = "ERP screens keep header and filters while loading (audit unit C)"


async def look_alikes(repo):
    """An epic with a task that has the very words of the item's title."""
    await mk_epic(repo)
    for s in ("Item pages batch 2: quote-led items", "Solution pages batch 1: material jobs",
              "Footer links to the areas", "Blog post on bike rental prices", "Hero photo shows the signboard", LOOK_ALIKE):
        await mk_task(repo, epic_id=1, summary=s)


@pytest.mark.parametrize("comes", ["never", "unfiled", "filed"])
async def test_auto_filing_leaves_a_waiting_item_alone(repo, comes):
    """For the whole wait, whether or not its issue is here (GitHub issue #112): filed onto a look-alike task, it would never
    join its own. After it the match is as good as any other."""
    await look_alikes(repo)
    title = LOOK_ALIKE
    await sync(repo, "orca", NOW, orca(title=title, claims=[CLAIM]))
    out = await autofile.run(repo, now=NOW + 900, mode="auto")
    assert out["items_filed"] == 0
    assert await repo.query("select * from filing_suggestions where subject_type = 'item'") == []
    if comes != "never":
        await sync(repo, SRC, NOW + 1000, issue(**(UNTRIAGED if comes == "unfiled" else {})))
    out = await autofile.run(repo, now=NOW + ISSUE_WAIT_SECONDS - 1, mode="auto")
    assert out["items_filed"] == 0 and (await row(repo, "helper#1"))["filing"] == "unfiled"
    # The match is a sure one, so only the wait held it back.
    out = await autofile.run(repo, now=NOW + ISSUE_WAIT_SECONDS, mode="auto")
    assert out["items_filed"] == 1 and (await task_of(repo, "helper#1"))["summary"] == title


@pytest.mark.parametrize("stranger", ["another issue", "no issue"])
async def test_an_item_its_issue_the_cron_and_a_sync_end_on_a_task_of_their_own(repo, stranger):
    """The order of GitHub issue #112: the cron ran between the issue's arrival and the item's next sync."""
    await look_alikes(repo)
    await repo.execute("delete from tasks where summary = ?", (LOOK_ALIKE,))
    other = [f"{SRC}:acme/app#9"] if stranger == "another issue" else []
    await sync(repo, "orca", NOW - 86400, orca("helper#9", title=LOOK_ALIKE, claims=other))
    await sync(repo, "orca", NOW - 80000, orca("helper#9", title=LOOK_ALIKE, claims=other))  # its wait is over: a task of its own
    mine = orca(title=LOOK_ALIKE, claims=[CLAIM], last_activity_at="2027-01-15T08:00:00Z")  # NOW: no match with a task made long after it
    await sync(repo, "orca", NOW, mine)
    await sync(repo, SRC, NOW + 155, issue(**UNTRIAGED))
    assert (await autofile.run(repo, now=NOW + 222, mode="auto"))["items_filed"] == 0
    await sync(repo, "orca", NOW + 235, mine)
    assert await same_task(repo, "helper#1", ISSUE) and not await same_task(repo, "helper#1", "helper#9")
    await autofile.run(repo, now=NOW + 2 * ISSUE_WAIT_SECONDS, mode="auto")
    assert await same_task(repo, "helper#1", ISSUE) and not await same_task(repo, "helper#1", "helper#9")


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
    await send("orca", orca(), orca("helper#2"))  # each has a task
    await send("orca", orca(claims=[CLAIM]), orca("helper#2", claims=[CLAIM]))
    out = await send(SRC, issue())
    assert out["own_tasks"] == 1 and await n_tasks(repo) == 3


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


async def test_the_guard_also_holds_for_an_issue_of_another_project(make_app, client_for):
    repo, iid, call = await linked_item(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await repo.execute("update items set project_id = (select id from projects where key = 'OTHER') where id = ?", (iid,))
    r = await call("/api/items/{iid}/filing", {"filing": "epic", "epic_key": "OTHER-E1"})
    assert (r.status_code, r.json()["detail"]) == (409, REFUSED)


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


@pytest.mark.parametrize("item_is", ["unfiled", "filed", "closed", "one of two"])
async def test_auto_filing_leaves_the_issue_of_one_open_item_alone(repo, item_is):
    """GitHub issue #99: filed onto a look-alike task while its item was on its way, the pair ended on two tasks."""
    await mk_epic(repo)
    title = "ERP screens keep header and filters while loading (audit unit C)"
    for s in ("Item pages batch 2: quote-led items", "Solution pages batch 1: material jobs",
              "Footer links to the areas", "Blog post on bike rental prices", "Hero photo shows the signboard", title):
        await mk_task(repo, epic_id=1, summary=s)
    mine = orca(claims=[CLAIM], title="Cedar")
    await sync(repo, "orca", NOW, mine)
    if item_is == "filed":  # its wait ran out, so it has a task of its own when the issue comes
        await sync(repo, "orca", NOW + ISSUE_WAIT_SECONDS, mine)
    elif item_is == "closed":
        await repo.execute("update items set status_category = 'canceled'")
    elif item_is == "one of two":  # an issue that two items link belongs to neither
        await sync(repo, "orca", NOW, orca(external_id="helper#2", claims=[CLAIM], title="Maple"))
    late = NOW + ISSUE_WAIT_SECONDS + 60
    await sync(repo, SRC, late, issue(**{**UNTRIAGED, "title": title}))
    out = await autofile.run(repo, now=late, mode="auto")
    if item_is in ("closed", "one of two"):
        assert out["items_filed"] == 1
        return
    assert out["items_filed"] == 0
    await sync(repo, "orca", late + 60, mine)
    assert await same_task(repo, "helper#1", ISSUE)
