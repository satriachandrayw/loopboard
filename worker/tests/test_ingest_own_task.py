"""Items that ask for their own task (Orca items): own tasks, claims, joins, the task's waiter
(docs/design-lifecycle-connectors.md, Part 1)."""
import json

from loopboard.model import AUTO_DONE_WHEN
from tests.test_auth import add_token
from tests.test_ingest import T1, T2, item, mk_epic, post, row, setup
from tests.test_reads import mk_task

NEW_COUNTERS = ("own_tasks", "claims_filed", "claims_elsewhere", "decisions_linked", "decision_link_refused")


async def task_of(repo, ext):
    return await repo.first("select t.* from tasks t join items i on i.task_id = t.id where i.external_id = ?", (ext,))


async def n_tasks(repo):
    return (await repo.first("select count(*) n from tasks"))["n"]


def orca(ext="helper#1", **over):
    d = dict(external_id=ext, project_key="DEMO", own_task=True)
    d.update(over)
    return item(**d)


async def orca_app(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="orca")
    await mk_epic(repo)  # project DEMO
    return app, repo, t


# --- Task 1: own tasks ---

async def test_own_task_item_gets_a_standalone_task(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    r = await post(client_for, app, t, [orca(task_description="Why and what", task_done_when="PR merged")],
                   source="orca")
    assert r.status_code == 200, r.text
    assert r.json()["own_tasks"] == 1
    task = await task_of(repo, "helper#1")
    assert (task["key"], task["summary"], task["description"], task["done_when"], task["epic_id"]) == (
        "DEMO-1", "A", "Why and what", "PR merged", None)
    assert task["origin_item_id"] == (await row(repo, "helper#1"))["id"]
    assert (await row(repo, "helper#1"))["filing"] == "standalone"
    r = await post(client_for, app, t, [orca(last_activity_at=T2)], source="orca")
    assert r.json()["own_tasks"] == 0 and await n_tasks(repo) == 1


async def test_own_task_defaults_task_text(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca()], source="orca")
    task = await task_of(repo, "helper#1")
    assert (task["description"], task["done_when"]) == ("Created from orca:helper#1", AUTO_DONE_WHEN)


async def test_own_task_without_project_stays_unfiled_then_files(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    r = await post(client_for, app, t, [orca(project_key=None)], source="orca")
    assert r.json()["own_tasks"] == 0 and await n_tasks(repo) == 0
    assert (await row(repo, "helper#1"))["filing"] == "unfiled"
    r = await post(client_for, app, t, [orca(last_activity_at=T2)], source="orca")
    assert r.json()["own_tasks"] == 1
    assert (await row(repo, "helper#1"))["filing"] == "standalone"


async def test_title_key_wins_over_own_task(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    r = await post(client_for, app, t, [orca(title="x", task_key="DEMO-1")], source="orca")
    assert r.json()["own_tasks"] == 0 and r.json()["linked_task"] == 1
    assert (await task_of(repo, "helper#1"))["key"] == "DEMO-1"


async def test_epic_key_task_takes_the_item_text(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca(epic_key="DEMO-E1", task_done_when="Shipped")], source="orca")
    task = await task_of(repo, "helper#1")
    assert (task["epic_id"], task["done_when"]) == (1, "Shipped")


async def test_human_filing_wins_over_own_task(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    await post(client_for, app, t, [orca(project_key=None)], source="orca")
    await repo.execute("update items set filing = 'ignored' where external_id = 'helper#1'")
    r = await post(client_for, app, t, [orca(last_activity_at=T2)], source="orca")
    assert r.json()["own_tasks"] == 0 and await n_tasks(repo) == 0


async def test_plain_items_unchanged(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await mk_epic(repo)
    r = await post(client_for, app, t, [item(project_key="DEMO")])
    body = r.json()
    assert all(body[k] == 0 for k in NEW_COUNTERS)
    assert (await row(repo))["filing"] == "unfiled" and await n_tasks(repo) == 0


async def test_new_fields_validate(make_app, client_for):
    app, repo, t = await orca_app(make_app, client_for)
    bad = [orca(claims=["nocolon"]), orca(claims=[f"github:a/b#{n}" for n in range(51)]),
           orca(decision_codes=["D-" + "1" * 39]), orca(task_done_when="x" * 301),
           orca(task_description=""), orca(decision_codes=[f"D-{n}" for n in range(21)])]
    for b in bad:
        r = await post(client_for, app, t, [b], source="orca")
        assert r.status_code == 422, b
