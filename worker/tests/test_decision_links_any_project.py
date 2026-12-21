"""The link rule reaches the card the asker named (GitHub issue #33): for a decision first seen closed
with no project, for a key in another project than the guessed one, and through `target` (the item the
answer goes to). A decision that already has a card keeps it."""
from tests.test_ingest import CountingD1, NOW, mk_epic, post, setup
from tests.test_ingest_decisions import PAST, ask_item, decision, devents, seed_project
from tests.test_reads import mk_item, mk_task

CLOSED = dict(project_key=None, status_category="done", waiting_on=None)


def answered(**dec):
    return {"status": "answered", "answer": "yes", "answered_by": "human:owner", "answered_via": "loopboard",
            "answered_at": PAST, **dec}


async def two_projects(repo):
    """DEMO (DEMO-E1, DEMO-1) and OTHER (OTHER-E1, OTHER-1). Returns the ids."""
    demo_task = await seed_project(repo)
    await mk_epic(repo, "OTHER-E1", "OTHER")
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    other_task = await mk_task(repo, epic_id=other_epic)
    pid = {r["key"]: r["id"] for r in await repo.query("select id, key from projects")}
    return demo_task, other_task, pid


async def test_closed_ask_without_project_links_by_task_argument(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    demo_task, _, pid = await two_projects(repo)
    r = await post(client_for, app, t, [ask_item(**CLOSED, dec=answered(task="DEMO-1"))])
    assert r.status_code == 200, r.text
    assert r.json()["unknown_decision_task"] == 0
    d = await decision(repo)
    assert (d["task_id"], d["project_id"], d["link_how"], d["status"]) == (demo_task, pid["DEMO"], "task", "answered")
    # Still no ask item and no ask task for a closed ask without a project.
    assert (await repo.first("select count(*) as n from items where external_id = 'ask-c-1'"))["n"] == 0


async def test_closed_ask_without_project_links_by_a_key_in_the_question(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, other_task, pid = await two_projects(repo)
    await post(client_for, app, t, [ask_item(question="Ship OTHER-1 today?", **CLOSED, dec=answered())])
    d = await decision(repo)
    assert (d["task_id"], d["project_id"], d["link_how"]) == (other_task, pid["OTHER"], "text")


async def test_closed_ask_without_project_and_no_card_stays_unsorted(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await two_projects(repo)
    await post(client_for, app, t, [ask_item(question="Ship it?", **CLOSED, dec=answered(task="DEMO-99"))])
    d = await decision(repo)
    assert (d["task_id"], d["epic_id"], d["project_id"], d["link_how"]) == (None, None, None, "none")


async def test_task_argument_in_another_project_links_and_moves_the_decision(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, other_task, pid = await two_projects(repo)
    r = await post(client_for, app, t, [ask_item(project_key="DEMO", dec={"task": "OTHER-1"})])
    assert r.json()["unknown_decision_task"] == 0
    d = await decision(repo)
    assert (d["task_id"], d["project_id"], d["link_how"]) == (other_task, pid["OTHER"], "task")


async def test_epic_key_in_another_project_links_the_epic(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    await post(client_for, app, t, [ask_item(project_key="DEMO", dec={"task": "OTHER-E1"})])
    d = await decision(repo)
    epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    assert (d["task_id"], d["epic_id"], d["project_id"], d["link_how"]) == (None, epic, pid["OTHER"], "task")


async def test_single_key_in_the_question_in_another_project_links(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, other_task, pid = await two_projects(repo)
    await post(client_for, app, t, [ask_item(question="Is OTHER-1 ready?", project_key="DEMO", dec={})])
    d = await decision(repo)
    assert (d["task_id"], d["project_id"], d["link_how"]) == (other_task, pid["OTHER"], "text")


async def test_own_project_key_wins_over_a_key_elsewhere(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    demo_task, _, pid = await two_projects(repo)
    await post(client_for, app, t, [ask_item(question="DEMO-1 or OTHER-1 first?", project_key="DEMO", dec={})])
    d = await decision(repo)
    assert (d["task_id"], d["project_id"], d["link_how"]) == (demo_task, pid["DEMO"], "text")


async def test_two_keys_elsewhere_are_no_match(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    await mk_task(repo, epic_id=other_epic)  # OTHER-2
    await post(client_for, app, t, [ask_item(question="OTHER-1 or OTHER-2?", project_key="DEMO", dec={})])
    d = await decision(repo)
    assert (d["task_id"], d["project_id"], d["link_how"]) == (None, pid["DEMO"], "project")


async def test_target_links_to_the_task_of_the_item_the_answer_goes_to(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await two_projects(repo)
    pid = {r["key"]: r["id"] for r in await repo.query("select id, key from projects")}
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    ids = {
        "card": await mk_item(repo, "t_0123abcd", epic_id=other_epic, project_id=pid["OTHER"], title="card"),
        "pr": await mk_item(repo, "acme/app#12", epic_id=other_epic, project_id=pid["OTHER"], source="github",
                            title="pr"),
        "issue": await mk_item(repo, "acme/app#30", epic_id=other_epic, project_id=pid["OTHER"],
                               source="github-issues", title="issue"),
        "clip": await mk_item(repo, "ABC-123", epic_id=other_epic, project_id=pid["OTHER"], source="paperclip",
                              title="clip"),
    }
    tasks = {k: (await repo.first("select task_id from items where id = ?", (v,)))["task_id"] for k, v in ids.items()}
    await post(client_for, app, t, [
        ask_item("c-card", project_key="DEMO", dec={"target": "kanban:t_0123abcd"}),
        ask_item("c-pr", project_key="DEMO", dec={"target": "github:acme/app#12"}),
        ask_item("c-issue", **CLOSED, dec=answered(target="github:acme/app#30")),
        ask_item("c-clip", project_key="DEMO", dec={"target": "paperclip:ABC-123"}),
        ask_item("c-none", project_key="DEMO", dec={"target": "kanban:t_ffffffff"}),
    ])
    got = {c: await decision(repo, c) for c in ("c-card", "c-pr", "c-issue", "c-clip", "c-none")}
    assert (got["c-card"]["task_id"], got["c-card"]["project_id"], got["c-card"]["link_how"]) == (
        tasks["card"], pid["OTHER"], "card_id")
    assert (got["c-pr"]["task_id"], got["c-pr"]["link_how"]) == (tasks["pr"], "pr")
    assert (got["c-issue"]["task_id"], got["c-issue"]["project_id"], got["c-issue"]["link_how"]) == (
        tasks["issue"], pid["OTHER"], "pr")
    assert (got["c-clip"]["task_id"], got["c-clip"]["link_how"]) == (tasks["clip"], "tracker_key")
    assert (got["c-none"]["task_id"], got["c-none"]["project_id"], got["c-none"]["link_how"]) == (
        None, pid["DEMO"], "project")
    # The target the asker gave stays the target.
    assert got["c-card"]["target"] == "kanban:t_0123abcd" and got["c-issue"]["target"] == "github:acme/app#30"


async def test_named_key_comes_before_the_target(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    demo_task, _, pid = await two_projects(repo)
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    await mk_item(repo, "t_0123abcd", epic_id=other_epic, project_id=pid["OTHER"], title="card")
    await post(client_for, app, t, [ask_item(project_key="DEMO", dec={"task": "DEMO-1", "target": "kanban:t_0123abcd"})])
    d = await decision(repo)
    assert (d["task_id"], d["link_how"]) == (demo_task, "task")


async def test_canceled_target_task_is_no_match(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    await mk_item(repo, "t_0123abcd", epic_id=other_epic, project_id=pid["OTHER"], title="card", cat="canceled")
    await post(client_for, app, t, [ask_item(project_key="DEMO", dec={"target": "kanban:t_0123abcd"})])
    d = await decision(repo)
    assert (d["task_id"], d["link_how"]) == (None, "project")


async def test_a_decision_that_has_a_card_keeps_it(make_app, client_for):
    """The rule runs once, when the decision is new: a later payload naming another card, in any project or
    through its target, never moves it; nor does a decision filed to a project by hand get a card."""
    app, repo, t = await setup(make_app, client_for)
    demo_task, _, pid = await two_projects(repo)
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    await mk_item(repo, "t_0123abcd", epic_id=other_epic, project_id=pid["OTHER"], title="card")
    await post(client_for, app, t, [ask_item(project_key="DEMO", dec={"task": "DEMO-1"})])
    await post(client_for, app, t, [ask_item("c-2", project_key="DEMO", question="Ship it?", dec={})])
    await repo.execute("update decisions set link_how = 'manual' where reply_code = 'c-2'")
    before = {c: await decision(repo, c) for c in ("c-1", "c-2")}
    await post(client_for, app, t, [
        ask_item(project_key="DEMO", question="Ship OTHER-1?", dec={"task": "OTHER-1", "target": "kanban:t_0123abcd"}),
        ask_item("c-2", project_key="DEMO", question="Ship OTHER-1?", dec={"task": "OTHER-1"}),
        ask_item(project_key="DEMO", dec=answered(task="OTHER-1")),
    ])
    after = {c: await decision(repo, c) for c in ("c-1", "c-2")}
    assert (after["c-1"]["task_id"], after["c-1"]["project_id"], after["c-1"]["link_how"]) == (
        demo_task, pid["DEMO"], "task")
    assert (after["c-2"]["task_id"], after["c-2"]["project_id"], after["c-2"]["link_how"]) == (
        None, pid["DEMO"], "manual")
    assert [before[c][k] for c in before for k in ("task_id", "epic_id", "project_id", "link_how")] == [
        after[c][k] for c in after for k in ("task_id", "epic_id", "project_id", "link_how")]
    assert await devents(repo, "decision.linked") == []


async def test_100_decisions_linking_across_projects_keep_the_d1_budget(client_for):
    """Cross-project keys and targets ride in the same selects as before: no extra D1 call."""
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_auth import add_token

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: NOW)
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    _, _, pid = await two_projects(repo)
    other_epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    await mk_item(repo, "t_0123abcd", epic_id=other_epic, project_id=pid["OTHER"], title="card")
    counter = CountingD1(db)

    def batch(n, suffix, with_decision):
        out = []
        for i in range(n):
            dec = None
            if with_decision:
                dec = ({"task": "OTHER-1"}, {"target": "kanban:t_0123abcd"}, {"options": ["yes", "no"]},
                       answered(task="OTHER-1"))[i % 4]
            kw = CLOSED if with_decision and i % 4 == 3 else {}
            q = f"Ship step {i}?" if i % 4 in (0, 1) else f"Ship OTHER-1 step {i}?"
            out.append(ask_item(f"{suffix}-{i}", question=q, dec=dec, **kw))
        return out

    await post(client_for, app, t, batch(100, "p", False))
    plain = counter.calls
    counter.calls = 0
    r = await post(client_for, app, t, batch(100, "d", True))
    assert r.status_code == 200 and r.json()["decisions_created"] == 100, r.text
    # The 75 open asks name OTHER-1, so their tasks are made in OTHER (#54) and join OTHER-E1 (#44): that one epic
    # is recomputed, four more calls (epic, tasks, items, and its write as its column moves), the same for 1
    # decision or 100.
    assert counter.calls <= plain + 3 + 4, (counter.calls, plain)
    homes = await repo.query("select p.key, count(*) as n from tasks t join projects p on p.id = t.project_id "
                             "where t.reply_code is not null group by p.key")
    assert {x["key"]: x["n"] for x in homes} == {"DEMO": 100, "OTHER": 75}  # the plain asks stay in DEMO
    linked = await repo.query("select link_how, count(*) as n from decisions group by link_how order by link_how")
    assert {x["link_how"]: x["n"] for x in linked} == {"card_id": 25, "task": 50, "text": 25}
