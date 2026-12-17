"""Agent follow-ups (GitHub issue #43): a step an agent owes shows on the task it names, else on its source's
standing task, never in Unfiled; a full listing closes the rows it no longer reports; a housekeeping ignore does
not hide a row the source still reports; a follow-up row does not make its task wait on the human."""
from tests.test_auth import add_token, bearer
from tests.test_ingest import T1, T2, mk_epic, row, setup
from tests.test_reads import mk_item, mk_task

T3 = "2026-11-12T11:00:00+07:00"
SRC = "hermes-threads"


def fu(ext, **over):
    d = dict(external_id=ext, title=f"Step {ext}", status_category="todo", raw_status="background_lost",
             owner="agent:hermes", waiting_on="agent:hermes", project_key="HERMES", last_activity_at=T1,
             follow_up=True)
    d.update(over)
    return d


def standing(**over):
    d = dict(external_id="standing", title="Hermes owed follow-ups", status_category="in_progress",
             owner="agent:hermes", waiting_on="agent:hermes", project_key="HERMES", last_activity_at=T1,
             own_task=True, standing=True)
    d.update(over)
    return d


async def post(client_for, app, t, items, **extra):
    async with client_for(app) as c:
        return await c.post("/api/ingest", json={"source": SRC, "items": items, **extra}, headers=bearer(t))


async def board(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source=SRC)
    await mk_epic(repo, "HERMES-E1", "HERMES")
    await mk_epic(repo, "DEMO-E1", "DEMO")
    card_task = await mk_task(repo, epic_id=2, summary="Review the case list", waiting_on="agent:coder")  # DEMO-1
    await mk_item(repo, "t_card", epic_id=2, cat="review", filing="epic")
    await repo.execute("update items set task_id = ? where external_id = 't_card'", (card_task,))
    return app, repo, t


async def task_key_of(repo, ext):
    r = await repo.first("select t.key from items i join tasks t on t.id = i.task_id where i.source = ? "
                         "and i.external_id = ?", (SRC, ext))
    return r and r["key"]


async def test_a_follow_up_naming_a_card_shows_on_the_cards_task(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    r = await post(client_for, app, t, [standing(), fu("card_idle:t_card", about=["kanban:t_card"])])
    assert r.status_code == 200, r.text
    assert await task_key_of(repo, "card_idle:t_card") == "DEMO-1"
    stored = await row(repo, "card_idle:t_card")
    assert (stored["filing"], stored["project_id"]) == ("epic", (await repo.first(
        "select id from projects where key='DEMO'"))["id"])
    assert r.json()["follow_ups_placed"] == 1


async def test_a_follow_up_naming_a_task_key_shows_on_that_task(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [standing(), fu("cron_failed:x", task_key="DEMO-1")])
    assert await task_key_of(repo, "cron_failed:x") == "DEMO-1"


async def test_a_follow_up_naming_no_known_card_shows_on_the_standing_task(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    r = await post(client_for, app, t, [standing(), fu("background_lost:p1"),
                                        fu("card_idle:t_gone", about=["kanban:t_gone"])])
    assert r.status_code == 200, r.text
    made = await task_key_of(repo, "standing")
    assert made and made.startswith("HERMES-")
    assert await task_key_of(repo, "background_lost:p1") == made
    assert await task_key_of(repo, "card_idle:t_gone") == made
    # the next run finds the same standing task, and makes no second one
    await post(client_for, app, t, [standing(last_activity_at=T2), fu("background_lost:p2", last_activity_at=T2)])
    assert await task_key_of(repo, "background_lost:p2") == made
    n = (await repo.first("select count(*) n from tasks where project_id = (select id from projects "
                          "where key='HERMES')"))["n"]
    assert n == 1


async def test_the_standing_task_can_be_an_existing_task(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await mk_task(repo, epic_id=1, summary="Hermes owed follow-ups", waiting_on="agent:hermes")  # HERMES-1
    await post(client_for, app, t, [standing(task_key="HERMES-1"), fu("background_lost:p1")])
    assert await task_key_of(repo, "standing") == "HERMES-1"
    assert await task_key_of(repo, "background_lost:p1") == "HERMES-1"


async def test_no_follow_up_shows_in_unfiled(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    r = await post(client_for, app, t, [standing(), fu("background_lost:p1"), fu("card_idle:t_card",
                                                                                 about=["kanban:t_card"])])
    assert r.status_code == 200, r.text
    rt = await add_token(repo, name="reader", scopes="read")
    async with client_for(app) as c:
        listed = (await c.get("/api/unfiled", headers=bearer(rt))).json()
    assert [i for i in listed if i["source"] == SRC] == []


async def test_a_follow_up_whose_cause_is_gone_closes_on_a_full_run(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [standing(), fu("background_lost:stale"), fu("background_lost:real")])
    # the full run: the feed still reports `real` (and `waiting`, not sent yet), no longer `stale`
    r = await post(client_for, app, t, [standing(last_activity_at=T2), fu("background_lost:real", last_activity_at=T2)],
                   still_open=["standing", "background_lost:real", "background_lost:waiting"])
    assert r.status_code == 200, r.text
    assert r.json()["closed_gone"] == 1
    assert (await row(repo, "background_lost:stale"))["status_category"] == "done"
    assert (await row(repo, "background_lost:real"))["status_category"] == "todo"
    assert (await row(repo, "standing"))["status_category"] == "in_progress"
    ev = await repo.first("select payload from events where kind = 'item.updated' and subject_id = ? "
                          "order by id desc", ((await row(repo, "background_lost:stale"))["id"],))
    assert '"gone_from_source": true' in ev["payload"]
    # a second full run closes nothing more
    r = await post(client_for, app, t, [standing(last_activity_at=T3)], still_open=["standing", "background_lost:real"])
    assert r.json()["closed_gone"] == 0


async def test_a_run_without_a_full_listing_closes_nothing(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [standing(), fu("background_lost:a"), fu("background_lost:b")])
    r = await post(client_for, app, t, [standing(last_activity_at=T2)])  # partial: no still_open
    assert r.json().get("closed_gone", 0) == 0
    assert {(await row(repo, e))["status_category"] for e in ("background_lost:a", "background_lost:b")} == {"todo"}


async def test_a_full_listing_closes_only_its_own_source(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    r = await post(client_for, app, t, [standing()], still_open=["standing"])
    assert r.status_code == 200, r.text
    assert (await row(repo, "t_card"))["status_category"] == "review"


async def test_a_reported_follow_up_survives_a_housekeeping_ignore(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [standing(), fu("background_lost:real"), fu("card_idle:t_card",
                                                                               about=["kanban:t_card"])])
    # the daily triage ignores both rows
    await repo.execute("update items set filing = 'ignored', task_id = null where source = ?", (SRC,))
    await repo.execute("update items set filing = 'standalone' where external_id = 'standing'")
    await repo.execute("update items set task_id = (select id from tasks where origin_item_id = items.id) "
                       "where external_id = 'standing'")
    await post(client_for, app, t, [standing(last_activity_at=T2), fu("background_lost:real", last_activity_at=T2),
                                    fu("card_idle:t_card", about=["kanban:t_card"], last_activity_at=T2)],
               still_open=["standing", "background_lost:real", "card_idle:t_card"])
    assert await task_key_of(repo, "card_idle:t_card") == "DEMO-1"
    assert (await row(repo, "background_lost:real"))["filing"] == "standalone"
    assert await task_key_of(repo, "background_lost:real") == await task_key_of(repo, "standing")


async def test_a_follow_up_on_a_task_does_not_make_it_wait_on_the_human(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [standing(), fu("card_idle:t_card", about=["kanban:t_card"]),
                                    fu("background_lost:p1")])
    rt = await add_token(repo, name="reader", scopes="read")
    async with client_for(app) as c:
        for key in ("DEMO-1", await task_key_of(repo, "standing")):
            task = (await c.get(f"/api/tasks/{key}", headers=bearer(rt))).json()
            assert "waits on you" not in task["reason"], (key, task["reason"])
            assert "blocked_needs_input" not in task["flags"], key
            assert not (task["waiting_on"] or "").startswith("human:"), key
        needs = (await c.get("/api/needs-you", headers=bearer(rt))).json()
    assert needs == []


async def test_a_follow_up_that_needs_his_input_waits_on_him(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await post(client_for, app, t, [standing(), fu("card_idle:t_card", about=["kanban:t_card"],
                                                   status_category="blocked", blocked_reason="needs_input",
                                                   owner="human:owner", waiting_on="human:owner")])
    rt = await add_token(repo, name="reader", scopes="read")
    async with client_for(app) as c:
        task = (await c.get("/api/tasks/DEMO-1", headers=bearer(rt))).json()
    assert "blocked_needs_input" in task["flags"]


async def test_a_full_follow_up_run_keeps_the_ingest_read_cost(make_app, client_for):
    """A 100-row run (standing row, 99 follow-ups naming cards, a still-open list) stays within the ingest's
    10-call budget: the `about` refs ride in the claims select, the closing pass is one select."""
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1
    from tests.test_ingest import CountingD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: 1_800_000_000)
    t = await add_token(repo, name="bot", scopes="ingest", source=SRC)
    await mk_epic(repo, "HERMES-E1", "HERMES")
    rows = [standing()] + [fu(f"card_idle:t_{n}", about=[f"kanban:t_{n}"]) for n in range(99)]
    counter = CountingD1(db)
    r = await post(client_for, app, t, rows, still_open=[x["external_id"] for x in rows])
    assert r.status_code == 200 and r.json()["follow_ups_placed"] == 99
    assert counter.calls <= 10, counter.calls
    counter.calls = 0
    r = await post(client_for, app, t, [dict(x, last_activity_at=T2) for x in rows], still_open=["standing"])
    assert r.json()["closed_gone"] == 0 and counter.calls <= 10, counter.calls
    counter.calls = 0
    r = await post(client_for, app, t, rows[:1], still_open=["standing"])
    assert r.json()["closed_gone"] == 99 and counter.calls <= 10, counter.calls
