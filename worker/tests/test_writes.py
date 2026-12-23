import json

import pytest

from tests.test_auth import add_token, bearer

NOW = 1_800_000_000


async def setup(make_app):
    app, repo = make_app(clock=lambda: NOW)
    t = await add_token(repo, name="owner-tok", scopes="write")
    return app, repo, bearer(t)


async def req(client_for, app, h, method, path, body=None):
    async with client_for(app) as c:
        return await c.request(method, path, json=body, headers=h)


async def mk_project(client_for, app, h, key="DEMO"):
    return await req(client_for, app, h, "POST", "/api/projects", {"key": key, "name": key})


async def mk_epic(client_for, app, h, title="E", project="DEMO", **kw):
    kw.setdefault("waiting_on", "agent:a")
    kw.setdefault("goal", "Demo goal.")
    return await req(client_for, app, h, "POST", f"/api/projects/{project}/epics", {"title": title, **kw})


async def seeded(make_app, client_for, **epic_fields):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    await mk_epic(client_for, app, h, **epic_fields)
    return app, repo, h


async def add_item(repo, ext="1", cat="review", filing="unfiled", epic_id=None, project_id=None,
                   merged=None, live=None):
    """An item; a filed one gets its own task, as the 0002 backfill does."""
    from tests.test_reads import mk_task

    task_id = None
    if filing in ("epic", "standalone"):
        task_id = await mk_task(repo, project_id=project_id, epic_id=epic_id, last=1)
    return await repo.execute(
        "insert into items(source,external_id,project_id,epic_id,filing,title,status_category,merged_at,"
        "live_at,task_id,last_activity_at,created_at,updated_at) values('kanban',?,?,?,?,'t',?,?,?,?,1,1,1)",
        (ext, project_id, epic_id, filing, cat, merged, live, task_id))


async def epic(repo, key="DEMO-E1"):
    return await repo.first("select * from epics where key=?", (key,))


async def evs(repo, kind=None):
    rows = await repo.query("select * from events order by id")
    return [r for r in rows if kind is None or r["kind"] == kind]


async def test_create_epic_assigns_sequential_keys(make_app, client_for):
    app, repo, h = await setup(make_app)
    r = await mk_project(client_for, app, h)
    assert r.status_code == 201
    r1 = await mk_epic(client_for, app, h)
    r2 = await mk_epic(client_for, app, h, title="E2")
    assert (r1.status_code, r1.json()["key"], r2.json()["key"]) == (201, "DEMO-E1", "DEMO-E2")


async def test_create_epic_defaults_manual_todo_stage_idea(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    e = await epic(repo)
    assert (e["manual_column"], e["board_column"], e["stage"], e["last_activity_at"]) == (
        "todo", "todo", "idea", NOW)  # Backlog means parked, so a new epic starts in To do (#69)


async def test_create_epic_parks_in_backlog_when_asked(make_app, client_for):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    assert (await mk_epic(client_for, app, h, manual_column="backlog")).status_code == 201
    e = await epic(repo)
    assert (e["manual_column"], e["board_column"]) == ("backlog", "backlog")


async def test_duplicate_project_is_409_and_unknown_project_404(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    assert (await mk_project(client_for, app, h)).status_code == 409
    assert (await mk_epic(client_for, app, h, project="NOPE")).status_code == 404


async def test_patch_epic_rejects_derived_column(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "in_progress"})
    assert r.status_code == 422


async def test_patch_epic_empty_body_is_422(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    assert (await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {})).status_code == 422


async def test_patch_unknown_epic_is_404(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    assert (await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E9", {"stage": "spec"})).status_code == 404


async def test_patch_event_payload_has_changed_fields_only(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"stage": "spec"})
    assert r.status_code == 200 and r.json()["stage"] == "spec"
    (e,) = await evs(repo, "epic.updated")
    assert set(json.loads(e["payload"])) == {"stage"}


async def test_every_write_records_actor_and_via(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    eid = (await epic(repo))["id"]
    a = await add_item(repo, "1", epic_id=eid, filing="epic", merged=1)
    b = await add_item(repo, "2")
    await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"stage": "spec"})
    await req(client_for, app, h, "POST", "/api/epics/DEMO-E1/confirm-done", {})
    await req(client_for, app, h, "POST", f"/api/items/{b}/filing", {"filing": "ignored"})
    await req(client_for, app, h, "POST", f"/api/items/{a}/deployed", {"live_at": "2026-11-12T09:00:00Z"})
    r = await req(client_for, app, h, "POST", "/api/relations",
                  {"from_type": "item", "from_id": a, "to_type": "item", "to_id": b})
    await req(client_for, app, h, "DELETE", f"/api/relations/{r.json()['id']}")
    await req(client_for, app, h, "PUT", "/api/sources/kanban", {"stall_hours": 12})
    rows = await evs(repo)
    kinds = {e["kind"] for e in rows}
    assert {"project.created", "epic.created", "epic.updated", "epic.confirmed_done", "item.filed",
            "item.deployed", "relation.created", "relation.deleted", "source.updated"} <= kinds
    for e in rows:
        if e["kind"] != "epic.column_changed":
            assert (e["actor"], e["via"]) == ("owner-tok", "api"), e["kind"]


async def test_patch_recomputes_board_column(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert r.json()["column"] == "todo"
    assert (await epic(repo))["board_column"] == "todo"


async def test_confirm_done_moves_task_less_epic_to_done(make_app, client_for):
    # Tasks design: an epic with tasks follows them; confirm-done decides only an epic without tasks.
    app, repo, h = await seeded(make_app, client_for, manual_column="backlog")
    await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert (await epic(repo))["board_column"] == "todo"
    r = await req(client_for, app, h, "POST", "/api/epics/DEMO-E1/confirm-done", {})
    assert r.status_code == 200
    e = await epic(repo)
    assert (e["board_column"], e["done_confirmed_at"]) == ("done", NOW)


async def test_filing_moves_item_and_recomputes_both_epics(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for, manual_column="backlog")
    await mk_epic(client_for, app, h, title="E2", manual_column="todo")
    e1, e2 = (await epic(repo))["id"], (await epic(repo, "DEMO-E2"))["id"]
    i = await add_item(repo, "1", cat="in_progress", epic_id=e1, filing="epic")
    await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert (await epic(repo))["board_column"] == "in_progress"
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/filing", {"filing": "epic", "epic_key": "DEMO-E2"})
    assert r.status_code == 200
    assert (await epic(repo))["board_column"] == "todo"
    assert (await epic(repo, "DEMO-E2"))["board_column"] == "in_progress"
    it = await repo.first("select * from items where id=?", (i,))
    assert (it["epic_id"], it["filing"]) == (e2, "epic")


async def test_filing_standalone_needs_project_else_422(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    i = await add_item(repo, "1")
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/filing", {"filing": "standalone"})
    assert r.status_code == 422
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/filing",
                  {"filing": "standalone", "project_key": "DEMO"})
    assert r.status_code == 200
    it = await repo.first("select * from items where id=?", (i,))
    assert (it["filing"], it["epic_id"], it["project_id"]) == ("standalone", None, 1)


async def test_filing_epic_requires_epic_key_and_unknown_is_404(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    i = await add_item(repo, "1")
    assert (await req(client_for, app, h, "POST", f"/api/items/{i}/filing", {"filing": "epic"})).status_code == 422
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/filing", {"filing": "epic", "epic_key": "DEMO-E9"})
    assert r.status_code == 404
    assert (await req(client_for, app, h, "POST", "/api/items/999/filing", {"filing": "ignored"})).status_code == 404


async def test_filing_ignored_removes_item_from_derivation(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for, manual_column="backlog")
    eid = (await epic(repo))["id"]
    i = await add_item(repo, "1", cat="in_progress", epic_id=eid, filing="epic")
    await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert (await epic(repo))["board_column"] == "in_progress"
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/filing", {"filing": "ignored"})
    assert r.status_code == 200
    assert (await epic(repo))["board_column"] == "todo"
    assert (await repo.first("select epic_id from items where id=?", (i,)))["epic_id"] is None


async def test_deployed_requires_merged_pr(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    i = await add_item(repo, "1")
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/deployed", {"live_at": "2026-11-12T09:00:00Z"})
    assert r.status_code == 422
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/deployed", {"live_at": "2026-11-12T09:00:00"})
    assert r.status_code == 422


async def test_deployed_moves_epic_to_done_when_all_done(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for, manual_column="backlog")
    eid = (await epic(repo))["id"]
    i = await add_item(repo, "1", cat="review", epic_id=eid, filing="epic", merged=5)
    await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert (await epic(repo))["board_column"] == "review"
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/deployed", {"live_at": "2026-11-12T09:00:00+07:00"})
    assert r.status_code == 200
    assert (await repo.first("select live_at from items where id=?", (i,)))["live_at"] == 1_794_448_800
    assert (await epic(repo))["board_column"] == "done"


async def rel(a, b, **kw):
    return {"from_type": "item", "from_id": a, "to_type": "item", "to_id": b, **kw}


async def test_relation_requires_existing_endpoints(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    a = await add_item(repo, "1")
    r = await req(client_for, app, h, "POST", "/api/relations", await rel(a, 999))
    assert r.status_code == 404


async def test_relation_self_is_422(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    a = await add_item(repo, "1")
    assert (await req(client_for, app, h, "POST", "/api/relations", await rel(a, a))).status_code == 422


async def test_relation_duplicate_is_409(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    a, b = await add_item(repo, "1"), await add_item(repo, "2")
    assert (await req(client_for, app, h, "POST", "/api/relations", await rel(a, b))).status_code == 201
    assert (await req(client_for, app, h, "POST", "/api/relations", await rel(a, b))).status_code == 409


async def test_delete_relation_removes_row_and_logs_event(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    a, b = await add_item(repo, "1"), await add_item(repo, "2")
    rid = (await req(client_for, app, h, "POST", "/api/relations", await rel(a, b))).json()["id"]
    assert (await req(client_for, app, h, "DELETE", f"/api/relations/{rid}")).status_code == 204
    assert await repo.query("select * from relations") == []
    assert len(await evs(repo, "relation.deleted")) == 1
    assert (await req(client_for, app, h, "DELETE", f"/api/relations/{rid}")).status_code == 404


async def test_put_source_rejects_zero_hours(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    assert (await req(client_for, app, h, "PUT", "/api/sources/kanban", {"stall_hours": 0})).status_code == 422
    r = await req(client_for, app, h, "PUT", "/api/sources/kanban", {"stall_hours": 6})
    assert r.status_code == 200
    r = await req(client_for, app, h, "PUT", "/api/sources/kanban", {"stall_hours": 8})
    assert (await repo.first("select stall_hours from sources where name='kanban'"))["stall_hours"] == 8


async def test_read_scope_cannot_write(make_app, client_for):
    app, repo, _ = await setup(make_app)
    t = await add_token(repo, name="ro", scopes="read")
    assert (await mk_project(client_for, app, bearer(t))).status_code == 403


async def test_create_epic_without_waiting_on_is_422(make_app, client_for):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    assert (await mk_epic(client_for, app, h, waiting_on=None)).status_code == 422
    r = await mk_epic(client_for, app, h, waiting_on=None, manual_column="canceled")
    assert r.status_code == 201


async def test_patch_epic_waiting_on_null_only_when_canceled(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"waiting_on": None})
    assert r.status_code == 422
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1",
                  {"waiting_on": None, "manual_column": "canceled"})
    assert r.status_code == 200 and r.json()["waiting_on"] is None
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert r.status_code == 422
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1",
                  {"manual_column": "todo", "waiting_on": "human:owner", "question": "Go?", "answer_how": "Reply"})
    assert r.status_code == 200


async def test_confirm_done_requires_json_content_type(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    async with client_for(app) as c:
        r = await c.post("/api/epics/DEMO-E1/confirm-done", headers=h)
        assert r.status_code == 415
        r = await c.post("/api/epics/DEMO-E1/confirm-done", data={"x": "1"}, headers=h)
        assert r.status_code == 415
        r = await c.post("/api/epics/DEMO-E1/confirm-done", content="{}",
                         headers={**h, "Content-Type": "application/json"})
        assert r.status_code == 200
    assert (await epic(repo))["done_confirmed_at"] == NOW


async def test_put_source_rejects_trailing_newline_name(make_app, client_for):
    app, _, h = await setup(make_app)
    r = await req(client_for, app, h, "PUT", "/api/sources/kanban%0A", {"stall_hours": 6})
    assert r.status_code == 422


async def test_epic_urls_must_be_http_or_https(make_app, client_for):
    app, _, h = await seeded(make_app, client_for)
    for field in ("home_url", "spec_url", "plan_url"):
        for bad in ("javascript:alert(1)", "data:text/html,x", "ftp://x/y", "//x/y"):
            r = await mk_epic(client_for, app, h, **{field: bad})
            assert r.status_code == 422, (field, bad)
            r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {field: bad})
            assert r.status_code == 422, (field, bad)
    ok = await mk_epic(client_for, app, h, home_url="https://a.example/x", spec_url="http://a.example/y")
    assert ok.status_code == 201


async def test_deployed_rejects_far_future_live_at(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    i = await add_item(repo, "1", cat="done", merged=1)
    r = await req(client_for, app, h, "POST", f"/api/items/{i}/deployed", {"live_at": "2027-11-12T09:00:00Z"})
    assert r.status_code == 422
    assert (await repo.first("select live_at from items where id=?", (i,)))["live_at"] is None


def _blind_first(app, needle, result=None):
    """Make the app's repo miss the pre-check query, simulating a lost race."""
    repo = app.state.repo
    orig = repo.first

    async def first(sql, args=()):
        if needle in sql:
            return result
        return await orig(sql, args)

    repo.first = first


async def test_duplicate_project_race_is_409_not_500(make_app, client_for):
    app, _, h = await seeded(make_app, client_for)
    _blind_first(app, "select id from projects where key")
    r = await mk_project(client_for, app, h)
    assert r.status_code == 409


async def test_epic_seq_race_is_409_not_500(make_app, client_for):
    app, _, h = await seeded(make_app, client_for)
    _blind_first(app, "max(seq)", {"m": 0})
    r = await mk_epic(client_for, app, h)
    assert r.status_code == 409


async def test_duplicate_relation_race_is_409_not_500(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    await mk_epic(client_for, app, h, title="E2")
    body = {"from_type": "epic", "from_id": 1, "to_type": "epic", "to_id": 2}
    assert (await req(client_for, app, h, "POST", "/api/relations", body)).status_code == 201
    _blind_first(app, "select id from relations where kind='blocks'")
    assert (await req(client_for, app, h, "POST", "/api/relations", body)).status_code == 409


async def test_non_unique_integrity_error_is_not_409(make_app, client_for):
    import sqlite3
    app, repo, h = await seeded(make_app, client_for)

    async def boom(stmts):
        raise sqlite3.IntegrityError("NOT NULL constraint failed: projects.name")

    app.state.repo.batch = boom
    try:
        r = await mk_project(client_for, app, h, key="ZZZ")
    except sqlite3.IntegrityError:
        return
    assert r.status_code != 409


async def test_epic_write_responses_match_get_card(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    h = bearer(await add_token(repo, name="owner-tok", scopes="read,write"))
    await mk_project(client_for, app, h)
    created = await mk_epic(client_for, app, h)
    patched = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"stage": "spec"})
    done = await req(client_for, app, h, "POST", "/api/epics/DEMO-E1/confirm-done", {})
    assert (created.status_code, patched.status_code, done.status_code) == (201, 200, 200)
    get = await req(client_for, app, h, "GET", "/api/epics/DEMO-E1")
    card = get.json()["epic"]
    assert done.json() == card
    for r in (created, patched, done):
        body = r.json()
        assert set(body) == set(card)
        assert "board_column" not in body and "manual_column" not in body
    assert patched.json()["stage"] == "spec" and done.json()["column"] == "done"


async def test_create_epic_blank_goal_is_422(make_app, client_for):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    for g in ("", "   "):
        assert (await mk_epic(client_for, app, h, goal=g)).status_code == 422
    r = await req(client_for, app, h, "POST", "/api/projects/DEMO/epics", {"title": "E", "waiting_on": "agent:a"})
    assert r.status_code == 422
    r = await req(client_for, app, h, "POST", "/api/projects/DEMO/epics",
                  {"title": "E", "waiting_on": "agent:a", "goal": None})
    assert r.status_code == 422
    assert await epic(repo) is None


async def test_create_epic_goal_is_stored_stripped(make_app, client_for):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    r = await mk_epic(client_for, app, h, goal="  Ship it  ")
    assert r.status_code == 201 and r.json()["goal"] == "Ship it"
    assert (await epic(repo))["goal"] == "Ship it"


async def test_patch_goal_cannot_be_blanked_or_nulled(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    for g in (None, "", "  "):
        r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"goal": g})
        assert r.status_code == 422
    assert (await epic(repo))["goal"] == "Demo goal."
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"goal": " New "})
    assert r.status_code == 200 and r.json()["goal"] == "New"
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"title": "Renamed"})
    assert r.status_code == 200 and r.json()["goal"] == "New"


EPIC_RULE = "An epic waiting on a human needs a question and how to answer."


async def test_human_epic_needs_question(make_app, client_for):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    for partial in ({}, {"question": "Go?"}, {"answer_how": "Reply"}):
        r = await mk_epic(client_for, app, h, waiting_on="human:owner", **partial)
        assert (r.status_code, r.json()["detail"]) == (422, EPIC_RULE), partial
    r = await mk_epic(client_for, app, h, waiting_on="human:owner", question="Go?", answer_how="Reply",
                      reply_code="go DEMO")
    assert r.status_code == 201
    e = await epic(repo)
    assert (e["question"], e["answer_how"], e["reply_code"]) == ("Go?", "Reply", "go DEMO")
    assert json.loads((await evs(repo, "epic.created"))[0]["payload"])["question"] == "Go?"


async def test_patch_epic_to_human_needs_question(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"waiting_on": "human:owner"})
    assert (r.status_code, r.json()["detail"]) == (422, EPIC_RULE)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1",
                  {"waiting_on": "human:owner", "question": "Go?", "answer_how": "Reply"})
    assert r.status_code == 200
    assert json.loads((await evs(repo, "epic.updated"))[-1]["payload"])["answer_how"] == "Reply"
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"question": None})
    assert (r.status_code, r.json()["detail"]) == (422, EPIC_RULE)
    # an old human-waiting epic without a question keeps working for other patches
    await repo.execute("update epics set question = null where key = 'DEMO-E1'")
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"title": "Renamed"})
    assert r.status_code == 200


async def _idle_tasks(repo):
    from tests.test_reads import mk_task

    eid = (await epic(repo))["id"]
    old = NOW - 30 * 86400
    open_t = await mk_task(repo, epic_id=eid, summary="open", last=old)
    done_t = await mk_task(repo, epic_id=eid, summary="done", status="done", last=old)
    return open_t, done_t, old


async def _last(repo, tid):
    return (await repo.first("select last_activity_at from tasks where id=?", (tid,)))["last_activity_at"]


async def test_leaving_backlog_restarts_open_task_clock(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for, manual_column="backlog")
    open_t, done_t, old = await _idle_tasks(repo)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1", {"manual_column": "todo"})
    assert r.status_code == 200
    assert await _last(repo, open_t) == NOW
    assert await _last(repo, done_t) == old


async def test_staying_in_backlog_does_not_touch_tasks(make_app, client_for):
    app, repo, h = await seeded(make_app, client_for, manual_column="backlog")
    open_t, done_t, old = await _idle_tasks(repo)
    r = await req(client_for, app, h, "PATCH", "/api/epics/DEMO-E1",
                  {"manual_column": "backlog", "title": "Renamed"})
    assert r.status_code == 200
    assert await _last(repo, open_t) == old and await _last(repo, done_t) == old
