"""A question's task is made in the project of the card its decision names, and follows a later link there
(GitHub issue #54): through loopboard.moves (old key kept), with the reason in its activity; a task placed by hand
stays until the decision is linked to another card; a question with no card stays in the asking project."""
import json

from loopboard import moves
from tests.test_auth import ACCESS, KEY, NOW, add_token, jwk_of, rsa_verify
from tests.test_decision_task_mirror import ask
from tests.test_decisions_api import owner, put_link
from tests.test_ingest import T2, mk_epic, post
from tests.test_reads import mk_item, mk_task

T3 = "2026-11-12T11:00:00+07:00"


async def board(make_app):
    """DEMO asks (like a Hermes chat); OPS and WEB hold the cards."""
    clock = [NOW]
    app, repo = make_app(access=ACCESS, jwks={"k1": jwk_of(KEY)}, verify_sig=rsa_verify, clock=lambda: clock[0])
    t = await add_token(repo, name="bot", scopes="ingest,read", source="kanban")
    await mk_epic(repo, "DEMO-E1")
    await mk_epic(repo, "OPS-E1", "OPS")
    await mk_epic(repo, "WEB-E1", "WEB")
    await mk_task(repo, epic_id=1, summary="Demo card")   # DEMO-1 in DEMO-E1
    await mk_task(repo, epic_id=2, summary="Ops card")    # OPS-1 in OPS-E1
    await mk_task(repo, epic_id=3, summary="Web card")    # WEB-1 in WEB-E1
    return app, repo, t, clock


async def mirror(repo, code="D-1"):
    return await repo.first("select t.*, p.key as project_key, e.key as epic_key from tasks t "
                            "join projects p on p.id = t.project_id left join epics e on e.id = t.epic_id "
                            "where t.reply_code = ? order by t.id limit 1", (code,))


async def events(repo, task_id, kind):
    rows = await repo.query("select payload from events where subject_type = 'task' and subject_id = ? and kind = ? "
                            "order by id", (task_id, kind))
    return [json.loads(r["payload"]) for r in rows]


async def opens(client_for, app, key):
    async with client_for(app) as c:
        r = await c.get(f"/api/tasks/{key}", headers=owner())
    return r.json()["key"] if r.status_code == 200 else r.status_code


async def test_a_question_naming_a_card_elsewhere_gets_its_task_there(make_app, client_for):
    app, repo, t, _ = await board(make_app)
    r = await post(client_for, app, t, [ask(task="OPS-1")])
    assert r.status_code == 200 and r.json()["ask_tasks"] == 1, r.text
    m = await mirror(repo)
    assert (m["key"], m["epic_key"]) == ("OPS-2", "OPS-E1")
    [created] = await events(repo, m["id"], "task.created")
    assert (created["project_key"], created["why"]) == ("OPS", "its decision D-1 names OPS-1")
    assert await events(repo, m["id"], "task.moved") == []  # made there: it never had a DEMO key
    item = await repo.first("select p.key from items i join projects p on p.id = i.project_id "
                            "where i.external_id = 'D-1'")
    assert item["key"] == "OPS"
    # a resend changes nothing
    await post(client_for, app, t, [ask(task="OPS-1", at=T2)])
    assert (await mirror(repo))["key"] == "OPS-2"


async def test_a_question_linked_later_moves_its_task_once_keeping_its_old_key(make_app, client_for):
    app, repo, t, _ = await board(make_app)
    await post(client_for, app, t, [ask()])
    before = await mirror(repo)
    assert (before["key"], before["epic_id"]) == ("DEMO-2", None)
    await mk_item(repo, "t_ops", epic_id=2, filing="epic", project_id=2, last=0)
    await repo.execute("update items set task_id = (select id from tasks where key = 'OPS-1') "
                       "where external_id = 't_ops'")
    r = await post(client_for, app, t, [ask(at=T2), {
        "external_id": "t_ops", "title": "Ops card", "status_category": "in_progress", "waiting_on": "agent:a",
        "last_activity_at": T2, "decision_codes": ["D-1"]}])
    assert r.status_code == 200 and r.json()["decisions_linked"] == 1, r.text
    m = await mirror(repo)
    # OPS-2 is the task mk_item made for t_ops: the move takes the next free key
    assert (m["id"], m["key"], m["epic_key"]) == (before["id"], "OPS-3", "OPS-E1")
    [moved] = await events(repo, m["id"], "task.moved")
    assert {k: moved[k] for k in ("from", "to", "to_project", "why", "follows")} == {
        "from": "DEMO-2", "to": "OPS-3", "to_project": "OPS", "why": "its decision D-1 names OPS-1", "follows": "D-1"}
    assert await opens(client_for, app, "DEMO-2") == "OPS-3"
    # once: the next syncs move nothing more
    await post(client_for, app, t, [ask(at=T3)])
    assert (await mirror(repo))["key"] == "OPS-3" and len(await events(repo, m["id"], "task.moved")) == 1


async def test_a_link_changed_to_a_card_in_a_third_project_moves_it_again(make_app, client_for):
    app, repo, t, clock = await board(make_app)
    await post(client_for, app, t, [ask(task="OPS-1")])
    clock[0] = NOW + 10
    r = await put_link(client_for, app, owner(), "D-1", {"project_key": "WEB", "task_key": "WEB-1"})
    assert r.status_code == 200, r.text
    m = await mirror(repo)
    assert (m["key"], m["epic_key"]) == ("WEB-2", "WEB-E1")
    assert [(e["from"], e["to"]) for e in await events(repo, m["id"], "task.moved")] == [("OPS-2", "WEB-2")]
    assert await opens(client_for, app, "OPS-2") == "WEB-2"
    item = await repo.first("select p.key from items i join projects p on p.id = i.project_id "
                            "where i.external_id = 'D-1'")
    assert item["key"] == "WEB"


async def test_a_task_moved_by_hand_stays_until_the_decision_is_linked_to_another_card(make_app, client_for):
    app, repo, t, clock = await board(make_app)
    await post(client_for, app, t, [ask(task="OPS-1")])
    clock[0] = NOW + 10
    plan = await moves.plan(repo, src="OPS", dst="DEMO", tasks=["OPS-2"])
    await moves.apply(repo, plan, actor="owner", now=clock[0])
    assert (await mirror(repo))["project_key"] == "DEMO"
    clock[0] = NOW + 20
    # a resend and a link to the same card keep it where he put it
    await post(client_for, app, t, [ask(task="OPS-1", at=T2)])
    await put_link(client_for, app, owner(), "D-1", {"project_key": "OPS", "task_key": "OPS-1"})
    assert (await mirror(repo))["project_key"] == "DEMO"
    # linked to another card: the newer act wins
    clock[0] = NOW + 30
    await put_link(client_for, app, owner(), "D-1", {"project_key": "WEB", "task_key": "WEB-1"})
    m = await mirror(repo)
    assert (m["project_key"], m["epic_key"]) == ("WEB", "WEB-E1")


async def test_a_task_placed_by_hand_in_its_cards_project_counts_as_placed(make_app, client_for):
    """The 18 Dec hand moves: a task moved by hand into its card's project, epic set by hand, is left alone."""
    app, repo, t, clock = await board(make_app)
    await post(client_for, app, t, [ask()])
    await repo.execute("update decisions set task_id = (select id from tasks where key = 'OPS-1'), "
                       "project_id = (select id from projects where key = 'OPS'), link_how = 'manual'")
    clock[0] = NOW + 10
    await moves.apply(repo, await moves.plan(repo, src="DEMO", dst="OPS", tasks=["DEMO-2"]), actor="hermes",
                      now=clock[0])
    m = await mirror(repo)
    async with client_for(app) as c:
        assert (await c.patch(f"/api/tasks/{m['key']}", json={"epic_key": "OPS-E1"}, headers=owner())).status_code == 200
    n = len(await events(repo, m["id"], "task.moved"))
    clock[0] = NOW + 20
    await post(client_for, app, t, [ask(at=T2)])
    after = await mirror(repo)
    assert (after["key"], after["epic_key"]) == (m["key"], "OPS-E1")
    assert len(await events(repo, m["id"], "task.moved")) == n


async def test_a_question_naming_no_card_stays_in_the_asking_project(make_app, client_for):
    app, repo, t, _ = await board(make_app)
    await post(client_for, app, t, [ask()])
    m = await mirror(repo)
    assert (m["key"], m["epic_id"]) == ("DEMO-2", None)
    [created] = await events(repo, m["id"], "task.created")
    assert "why" not in created


async def test_a_question_naming_a_card_in_its_own_project_is_made_there(make_app, client_for):
    app, repo, t, _ = await board(make_app)
    await post(client_for, app, t, [ask(task="DEMO-1")])
    m = await mirror(repo)
    assert (m["key"], m["epic_key"]) == ("DEMO-2", "DEMO-E1")
