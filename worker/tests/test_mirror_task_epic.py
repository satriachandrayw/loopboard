"""An ask's mirror task takes the epic of the card its decision names (GitHub issue #44): at creation, when the
decision is linked later, and when the link changes; an epic set by hand is never overwritten, a card in another
project moves nothing, and each move is one `task.updated` event in the task's activity."""
import json

from tests.test_auth import ACCESS, KEY, NOW, access_app, add_token, bearer, jwk_of, rsa_verify
from tests.test_decision_task_mirror import ask
from tests.test_decisions_api import owner, put_link
from tests.test_ingest import T1, T2, mk_epic, post
from tests.test_reads import mk_item, mk_task

T3 = "2026-11-12T11:00:00+07:00"


async def board(make_app):
    app, repo = access_app(make_app)
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    await mk_epic(repo, "DEMO-E1")
    await mk_epic(repo, "DEMO-E2")
    await mk_epic(repo, "OPS-E1", "OPS")
    await mk_task(repo, epic_id=1, summary="Card one")   # DEMO-1 in DEMO-E1
    await mk_task(repo, epic_id=2, summary="Card two")   # DEMO-2 in DEMO-E2
    await mk_task(repo, project_id=1, summary="Loose")   # DEMO-3, no epic
    await mk_task(repo, epic_id=3, summary="Ops card")   # OPS-1 in OPS-E1
    return app, repo, t


async def mirror(repo, code="D-1"):
    return await repo.first("select t.*, e.key as epic_key from tasks t left join epics e on e.id = t.epic_id "
                            "where t.reply_code = ? order by t.id limit 1", (code,))


async def epic_events(repo, task_id):
    rows = await repo.query("select payload from events where subject_type = 'task' and subject_id = ? "
                            "and kind = 'task.updated' order by id", (task_id,))
    return [p for r in rows if "epic_key" in (p := json.loads(r["payload"]))]


async def test_a_mirror_task_takes_its_cards_epic_at_creation(make_app, client_for):
    app, repo, t = await board(make_app)
    r = await post(client_for, app, t, [ask(task="DEMO-1")])
    assert r.status_code == 200, r.text
    m = await mirror(repo)
    assert m["epic_key"] == "DEMO-E1"
    assert await epic_events(repo, m["id"]) == [{"epic_key": {"from": None, "to": "DEMO-E1"},
                                                 "why": "its decision D-1 names DEMO-1", "follows": "D-1"}]
    item = await repo.first("select filing, epic_id from items where task_id = ?", (m["id"],))
    assert (item["filing"], item["epic_id"]) == ("epic", m["epic_id"])
    # a resent ask changes nothing more
    await post(client_for, app, t, [ask(task="DEMO-1", at=T2)])
    assert len(await epic_events(repo, m["id"])) == 1


async def test_a_mirror_task_follows_a_link_made_later_and_a_changed_link(make_app, client_for):
    app, repo, t = await board(make_app)
    await post(client_for, app, t, [ask()])
    assert (await mirror(repo))["epic_id"] is None
    assert (await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-1"})
            ).status_code == 200
    assert (await mirror(repo))["epic_key"] == "DEMO-E1"
    assert (await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-2"})
            ).status_code == 200
    m = await mirror(repo)
    assert m["epic_key"] == "DEMO-E2"
    assert [e["epic_key"] for e in await epic_events(repo, m["id"])] == [
        {"from": None, "to": "DEMO-E1"}, {"from": "DEMO-E1", "to": "DEMO-E2"}]
    # linked to a card with no epic: the mirror leaves the epic it followed
    await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-3"})
    assert (await mirror(repo))["epic_id"] is None
    # the next sync keeps it where the link says
    await post(client_for, app, t, [ask(at=T2)])
    assert (await mirror(repo))["epic_id"] is None


async def test_a_link_named_by_an_item_moves_the_mirror_in_the_same_sync(make_app, client_for):
    app, repo, t = await board(make_app)
    await post(client_for, app, t, [ask()])
    await mk_item(repo, "t_card", epic_id=2, filing="epic", project_id=1, last=0)
    await repo.execute("update items set task_id = 2 where external_id = 't_card'")
    r = await post(client_for, app, t, [dict(ask(at=T2)), {
        "external_id": "t_card", "title": "Card two", "status_category": "in_progress", "waiting_on": "agent:a",
        "last_activity_at": T2, "decision_codes": ["D-1"]}])
    assert r.status_code == 200 and r.json()["decisions_linked"] == 1, r.text
    assert (await mirror(repo))["epic_key"] == "DEMO-E2"


async def test_an_epic_set_by_hand_holds_until_the_decision_is_linked_again(make_app, client_for):
    clock = [NOW]
    app, repo = make_app(access=ACCESS, jwks={"k1": jwk_of(KEY)}, verify_sig=rsa_verify, clock=lambda: clock[0])
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    for key, project in (("DEMO-E1", "DEMO"), ("DEMO-E2", "DEMO")):
        await mk_epic(repo, key, project)
    await mk_task(repo, epic_id=1, summary="Card one")   # DEMO-1 in DEMO-E1
    await mk_task(repo, project_id=1, summary="Loose")   # DEMO-2, no epic

    async def at(step):
        clock[0] = NOW + step

    async def hand(epic_key):
        async with client_for(app) as c:
            r = await c.patch(f"/api/tasks/{m['key']}", json={"epic_key": epic_key}, headers=owner())
        assert r.status_code == 200, r.text

    await post(client_for, app, t, [ask(task="DEMO-1")])
    m = await mirror(repo)
    await at(10)
    await hand("DEMO-E2")
    await at(20)
    # a resent ask and the same link again keep the hand-set epic
    await post(client_for, app, t, [ask(task="DEMO-1", at=T2)])
    await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-1"})
    assert (await mirror(repo))["epic_key"] == "DEMO-E2"
    # linked to another card: the newer intent wins, the task follows the card
    await at(30)
    await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-2"})
    assert (await mirror(repo))["epic_id"] is None
    await at(40)
    await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-1"})
    assert (await mirror(repo))["epic_key"] == "DEMO-E1"
    # "No epic" set by hand holds too
    await at(50)
    await hand(None)
    await at(60)
    await post(client_for, app, t, [ask(task="DEMO-1", at=T3)])
    assert (await mirror(repo))["epic_id"] is None


async def test_a_card_in_another_project_takes_the_task_to_its_project_and_epic(make_app, client_for):
    # #54: a new ask's task is made in its card's project, so the epic rule then places it there.
    app, repo, t = await board(make_app)
    await post(client_for, app, t, [ask(task="OPS-1")])
    m = await mirror(repo)
    assert (m["key"].split("-")[0], m["epic_key"]) == ("OPS", "OPS-E1")


async def test_a_decision_naming_no_card_leaves_the_mirror_without_an_epic(make_app, client_for):
    app, repo, t = await board(make_app)
    await post(client_for, app, t, [ask()])
    m = await mirror(repo)
    assert m["epic_id"] is None and await epic_events(repo, m["id"]) == []
    rt = bearer(await add_token(repo, name="ro", scopes="read"))
    async with client_for(app) as c:
        fmt = (await c.get("/api/format", headers=rt)).json()
    assert m["key"] not in json.dumps(fmt)


async def test_the_epic_page_lists_the_moved_mirror(make_app, client_for):
    app, repo, t = await board(make_app)
    await post(client_for, app, t, [ask(task="DEMO-1", at=T3)])
    rt = bearer(await add_token(repo, name="ro", scopes="read"))
    async with client_for(app) as c:
        epic = (await c.get("/api/epics/DEMO-E1", headers=rt)).json()
    assert (await mirror(repo))["key"] in json.dumps(epic)
