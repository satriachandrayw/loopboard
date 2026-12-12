"""Items that ask for their own task (Orca items): own tasks, claims, joins, the task's waiter
(docs/design-lifecycle-connectors.md, Part 1)."""
import json

from loopboard.model import AUTO_DONE_WHEN
from tests.test_auth import add_token, bearer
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


# --- Task 2: claims and joining ---

def pr(ext="acme/app#7", **over):
    d = dict(external_id=ext, project_key="DEMO", status_category="review", waiting_on="human:owner")
    d.update(over)
    return item(**d)


def worker(ext="helper#1/ctx_a", **over):
    d = dict(external_id=ext, project_key="DEMO", status_category="done", waiting_on=None)
    d.update(over)
    return item(**d)


async def two_sources(make_app, client_for):
    app, repo, orca_t = await orca_app(make_app, client_for)
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    return app, repo, orca_t, gh


async def task_ids(repo):
    return {x["external_id"]: x["task_id"] for x in await repo.query("select external_id, task_id from items")}


async def test_claims_file_pr_and_workers_into_own_task(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await post(client_for, app, gh, [pr()], source="github")
    r = await post(client_for, app, o, [worker(), orca(claims=["github:acme/app#7", "orca:helper#1/ctx_a"])],
                   source="orca")
    assert (r.json()["claims_filed"], r.json()["own_tasks"]) == (2, 1)
    ids = await task_ids(repo)
    assert len(set(ids.values())) == 1 and None not in ids.values()
    assert await n_tasks(repo) == 1
    x = await row(repo, "acme/app#7")
    assert x["filing"] == "standalone"
    (e,) = await repo.query("select payload from events where kind = 'item.filed' and subject_id = ?", (x["id"],))
    assert json.loads(e["payload"])["claimed_by"] == "orca:helper#1"
    r = await post(client_for, app, o, [worker(), orca(claims=["github:acme/app#7", "orca:helper#1/ctx_a"])],
                   source="orca")
    assert (r.json()["claims_filed"], r.json()["claims_elsewhere"], r.json()["own_tasks"]) == (0, 0, 0)


async def test_claim_resolves_on_a_later_ingest(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    payload = [orca(claims=["github:acme/app#7"])]
    r = await post(client_for, app, o, payload, source="orca")
    assert (r.json()["claims_filed"], r.json()["own_tasks"]) == (0, 1)
    await post(client_for, app, gh, [pr()], source="github")
    assert (await row(repo, "acme/app#7"))["filing"] == "unfiled"
    r = await post(client_for, app, o, payload, source="orca")  # unchanged item: claims still run
    assert r.json()["claims_filed"] == 1
    ids = await task_ids(repo)
    assert ids["acme/app#7"] == ids["helper#1"] is not None


async def test_claim_never_moves_a_filed_item(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, gh, [pr(title="[DEMO-1] fix", task_key="DEMO-1"), pr("acme/app#8")],
               source="github")
    r = await post(client_for, app, o, [orca(claims=["github:acme/app#7", "github:acme/app#8"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_filed"], r.json()["claims_elsewhere"]) == (1, 1, 1)
    ids = await task_ids(repo)
    assert ids["acme/app#8"] == ids["helper#1"] != ids["acme/app#7"]


async def test_join_when_every_claimed_item_is_on_one_task(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1, made by hand
    await post(client_for, app, gh, [pr(task_key="DEMO-1"), pr("acme/app#8", task_key="DEMO-1")], source="github")
    r = await post(client_for, app, o, [worker(), orca(claims=["github:acme/app#7", "github:acme/app#8",
                                                               "orca:helper#1/ctx_a"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["linked_task"], r.json()["claims_filed"]) == (0, 1, 1)
    assert (await task_of(repo, "helper#1"))["key"] == "DEMO-1"
    assert (await task_of(repo, "helper#1/ctx_a"))["key"] == "DEMO-1"


async def test_partial_overlap_gets_own_task(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await mk_task(repo, epic_id=1)
    await mk_task(repo, epic_id=1)
    await post(client_for, app, gh, [pr(task_key="DEMO-1"), pr("acme/app#8", task_key="DEMO-2")], source="github")
    r = await post(client_for, app, o, [orca(claims=["github:acme/app#7", "github:acme/app#8"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_elsewhere"]) == (1, 2)


async def test_unfiled_claim_blocks_join(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await mk_task(repo, epic_id=1)
    await post(client_for, app, gh, [pr(task_key="DEMO-1"), pr("acme/app#8")], source="github")
    r = await post(client_for, app, o, [orca(claims=["github:acme/app#7", "github:acme/app#8"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_filed"], r.json()["claims_elsewhere"]) == (1, 1, 1)


async def test_no_join_into_a_task_made_from_the_same_source(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await post(client_for, app, gh, [pr()], source="github")
    await post(client_for, app, o, [orca(claims=["github:acme/app#7"])], source="orca")
    r = await post(client_for, app, o, [orca("helper#2", claims=["github:acme/app#7"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_elsewhere"]) == (1, 1)
    ids = await task_ids(repo)
    assert ids["acme/app#7"] == ids["helper#1"] != ids["helper#2"]


async def test_claim_ignores_other_project(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await post(client_for, app, gh, [pr(project_key="OTHER")], source="github")
    r = await post(client_for, app, o, [orca(claims=["github:acme/app#7"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_filed"]) == (1, 0)
    assert (await row(repo, "acme/app#7"))["filing"] == "unfiled"


async def test_claims_of_an_unfiled_item_do_nothing(make_app, client_for):
    app, repo, o, gh = await two_sources(make_app, client_for)
    await post(client_for, app, gh, [pr()], source="github")
    r = await post(client_for, app, o, [orca(project_key=None, claims=["github:acme/app#7"])], source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_filed"]) == (0, 0)


async def test_orca_shaped_ingest_d1_budget(client_for):
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_ingest import CountingD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: 1_800_000_000)
    o = await add_token(repo, name="orca", scopes="ingest", source="orca")
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    await mk_epic(repo)
    await post(client_for, app, gh, [pr(f"acme/app#{n}") for n in range(50)], source="github")
    items = [worker(f"helper#{n}/ctx_{n}") for n in range(50)] + [
        orca(f"helper#{n}", claims=[f"github:acme/app#{n}", f"orca:helper#{n}/ctx_{n}"],
             decision_codes=[f"D-{n}"]) for n in range(50)]
    counter = CountingD1(db)
    r = await post(client_for, app, o, items, source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_filed"]) == (50, 100)
    assert counter.calls <= 12, counter.calls
    counter.calls = 0
    r = await post(client_for, app, o, items, source="orca")
    assert (r.json()["own_tasks"], r.json()["claims_filed"], r.json()["created"]) == (0, 0, 0)
    assert counter.calls <= 12, counter.calls


# --- Part 2: any claiming item joins (a PR claims the Kanban card whose branch opened it) ---

async def card_and_pr(make_app, client_for):
    app, repo, _ = await setup(make_app, client_for, source="kanban")
    kb = await add_token(repo, name="kb", scopes="ingest", source="kanban")
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    await mk_epic(repo)  # project DEMO, epic DEMO-E1
    return app, repo, kb, gh


def card(ext="t_0000000a", **over):
    d = dict(external_id=ext, project_key="DEMO", status_category="in_progress", waiting_on="agent:coder")
    d.update(over)
    return item(**d)


async def test_pr_claiming_filed_card_joins_its_task(make_app, client_for):
    app, repo, kb, gh = await card_and_pr(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, kb, [card(task_key="DEMO-1")])
    r = await post(client_for, app, gh, [pr(title="fix: x", claims=["kanban:t_0000000a"])], source="github")
    assert r.status_code == 200, r.text
    assert (r.json()["linked_task"], r.json()["own_tasks"], r.json()["claims_filed"]) == (1, 0, 0)
    assert (await task_of(repo, "acme/app#7"))["key"] == "DEMO-1"
    assert (await row(repo, "acme/app#7"))["filing"] == "epic"


async def test_pr_joins_card_task_after_card_is_filed(make_app, client_for):
    app, repo, kb, gh = await card_and_pr(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, kb, [card()])
    payload = [pr(title="fix: x", claims=["kanban:t_0000000a"])]
    r = await post(client_for, app, gh, payload, source="github")
    assert (r.json()["linked_task"], r.json()["own_tasks"], r.json()["claims_filed"]) == (0, 0, 0)
    assert (await row(repo, "acme/app#7"))["filing"] == "unfiled"
    assert (await row(repo, "t_0000000a"))["filing"] == "unfiled"  # an unfiled PR files nothing
    w = await add_token(repo, name="filer", scopes="read,write")
    card_id = (await row(repo, "t_0000000a"))["id"]
    async with client_for(app) as c:
        lr = await c.post(f"/api/items/{card_id}/link", json={"task_key": "DEMO-1"}, headers=bearer(w))
    assert lr.status_code == 200, lr.text
    r = await post(client_for, app, gh, payload, source="github")  # the same payload, unchanged
    assert r.json()["linked_task"] == 1
    assert (await task_of(repo, "acme/app#7"))["key"] == "DEMO-1"
    (e,) = await repo.query("select payload from events where kind = 'item.filed' and subject_id = ?",
                            ((await row(repo, "acme/app#7"))["id"],))
    assert json.loads(e["payload"])["task_key"] == "DEMO-1"


async def test_pr_join_never_moves_a_filed_pr(make_app, client_for):
    app, repo, kb, gh = await card_and_pr(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await mk_task(repo, epic_id=1)  # DEMO-2
    await post(client_for, app, gh, [pr(title="fix: x")], source="github")
    await repo.execute("update items set filing = 'standalone', task_id = (select id from tasks where key = 'DEMO-2') "
                       "where external_id = 'acme/app#7'")
    await post(client_for, app, kb, [card(task_key="DEMO-1")])
    r = await post(client_for, app, gh, [pr(title="fix: x", claims=["kanban:t_0000000a"], last_activity_at=T2)],
                   source="github")
    assert r.json()["linked_task"] == 0 and r.json()["claims_elsewhere"] == 1
    assert (await task_of(repo, "acme/app#7"))["key"] == "DEMO-2"


async def test_title_key_wins_over_card_join(make_app, client_for):
    app, repo, kb, gh = await card_and_pr(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await mk_task(repo, epic_id=1)  # DEMO-2
    await post(client_for, app, kb, [card(task_key="DEMO-1")])
    r = await post(client_for, app, gh, [pr(title="fix(DEMO-2): x", claims=["kanban:t_0000000a"])],
                   source="github")
    assert (r.json()["title_key_links"], r.json()["claims_elsewhere"]) == (1, 1)
    assert (await task_of(repo, "acme/app#7"))["key"] == "DEMO-2"


async def test_pr_claim_of_card_in_other_project_does_not_join(make_app, client_for):
    app, repo, kb, gh = await card_and_pr(make_app, client_for)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    await mk_task(repo, epic_id=2)  # OTHER-1
    await post(client_for, app, kb, [card(project_key="OTHER", task_key="OTHER-1")])
    r = await post(client_for, app, gh, [pr(title="fix: x", claims=["kanban:t_0000000a"])], source="github")
    assert r.json()["linked_task"] == 0 and (await row(repo, "acme/app#7"))["filing"] == "unfiled"


async def test_join_ignores_same_source_claims(make_app, client_for):
    app, repo, kb, gh = await card_and_pr(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1
    await post(client_for, app, gh, [pr("acme/app#8", title="[DEMO-1] base", task_key="DEMO-1")], source="github")
    r = await post(client_for, app, gh, [pr(title="fix: x", claims=["github:acme/app#8"])], source="github")
    assert r.json()["linked_task"] == 0 and (await row(repo, "acme/app#7"))["filing"] == "unfiled"


async def test_pr_shaped_ingest_d1_budget(client_for):
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_ingest import CountingD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: 1_800_000_000)
    kb = await add_token(repo, name="kb", scopes="ingest", source="kanban")
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    await mk_epic(repo)
    await mk_task(repo, epic_id=1)
    await post(client_for, app, kb, [card(f"t_{n:08x}", task_key="DEMO-1") for n in range(50)])
    items = [pr(f"acme/app#{n}", title=f"fix: {n}", claims=[f"kanban:t_{n:08x}"]) for n in range(50)] + [
        pr(f"acme/app#{n}", title=f"fix(DEMO-1): {n}") for n in range(50, 100)]
    counter = CountingD1(db)
    r = await post(client_for, app, gh, items, source="github")
    assert (r.json()["linked_task"], r.json()["title_key_links"]) == (100, 50)
    assert counter.calls <= 11, counter.calls


# --- Part 4: own tasks carry their source's refs (Paperclip issues) ---

def issue(ext="OPS-1", **over):
    d = dict(external_id=ext, title="Fix the login page", project_key="DEMO", own_task=True,
             status_category="in_progress", waiting_on="agent:builder", task_refs=[ext])
    d.update(over)
    return item(**d)


async def paperclip_and_github(make_app, client_for):
    app, repo, pc = await setup(make_app, client_for, source="paperclip")
    gh = await add_token(repo, name="gh", scopes="ingest", source="github")
    await mk_epic(repo)  # project DEMO
    return app, repo, pc, gh


async def test_task_refs_written_once(make_app, client_for):
    app, repo, pc, _ = await paperclip_and_github(make_app, client_for)
    r = await post(client_for, app, pc, [issue()], source="paperclip")
    assert r.status_code == 200, r.text
    assert r.json()["own_tasks"] == 1
    task = await task_of(repo, "OPS-1")
    assert json.loads(task["refs"]) == ["OPS-1"]
    (ev,) = await repo.query("select payload from events where kind = 'task.created'")
    assert json.loads(ev["payload"])["refs"] == ["OPS-1"]
    r = await post(client_for, app, pc, [issue(task_refs=["OPS-2"], last_activity_at=T2)], source="paperclip")
    assert r.status_code == 200, r.text
    assert json.loads((await task_of(repo, "OPS-1"))["refs"]) == ["OPS-1"]


async def test_task_refs_file_prs(make_app, client_for):
    app, repo, pc, gh = await paperclip_and_github(make_app, client_for)
    await post(client_for, app, pc, [issue()], source="paperclip")
    r = await post(client_for, app, gh, [pr(title="fix(OPS-1): x")], source="github")
    assert r.json()["linked_task"] == 1
    assert (await task_of(repo, "acme/app#7"))["key"] == (await task_of(repo, "OPS-1"))["key"]


async def test_task_refs_file_a_pr_posted_before_the_issue(make_app, client_for):
    app, repo, pc, gh = await paperclip_and_github(make_app, client_for)
    payload = [pr(title="fix(OPS-1): x")]
    await post(client_for, app, gh, payload, source="github")
    assert (await row(repo, "acme/app#7"))["filing"] == "unfiled"
    await post(client_for, app, pc, [issue()], source="paperclip")
    r = await post(client_for, app, gh, payload, source="github")  # re-sent, unchanged
    assert r.json()["linked_task"] == 1
    assert (await task_of(repo, "acme/app#7"))["key"] == (await task_of(repo, "OPS-1"))["key"]


async def test_task_refs_only_on_own_tasks(make_app, client_for):
    app, repo, pc, _ = await paperclip_and_github(make_app, client_for)
    await mk_task(repo, epic_id=1)  # DEMO-1, refs []
    await post(client_for, app, pc, [issue(task_key="DEMO-1")], source="paperclip")
    assert json.loads((await task_of(repo, "OPS-1"))["refs"]) == []


async def test_task_refs_validate(make_app, client_for):
    app, repo, pc, _ = await paperclip_and_github(make_app, client_for)
    for refs in ([f"OPS-{n}" for n in range(11)], ["ops-1"], ["OPS-"], ["OPS-1 "], [""]):
        r = await post(client_for, app, pc, [issue(task_refs=refs)], source="paperclip")
        assert r.status_code == 422, refs


async def test_paperclip_shaped_ingest_d1_budget(client_for):
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_ingest import CountingD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: 1_800_000_000)
    pc = await add_token(repo, name="pc", scopes="ingest", source="paperclip")
    await mk_epic(repo)
    items = [issue(f"OPS-{n}") for n in range(90)] + [
        item(external_id=f"approval:{n}", title="Approve the hire", question="Approve the hire",
             answer_how="Approve or reject it on the Paperclip board.", reply_code=f"pc:{n:08d}",
             project_key="DEMO", waiting_on="human:owner") for n in range(10)]
    counter = CountingD1(db)
    r = await post(client_for, app, pc, items, source="paperclip")
    assert (r.json()["own_tasks"], r.json()["ask_tasks"]) == (90, 10)
    assert counter.calls <= 12, counter.calls
    counter.calls = 0
    r = await post(client_for, app, pc, items, source="paperclip")
    assert (r.json()["own_tasks"], r.json()["created"]) == (0, 0)
    assert counter.calls <= 12, counter.calls
