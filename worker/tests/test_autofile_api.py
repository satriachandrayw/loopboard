"""HTTP routes of auto-filing (docs/api.md, Filing suggestions)."""
from loopboard import autofile
from tests.test_auth import add_token, bearer
from tests.test_autofile import seed
from tests.test_reads import NOW

JSON = {"Content-Type": "application/json"}


async def world(make_app):
    app, repo = make_app(clock=lambda: NOW + 1000)
    s = await seed(repo)
    await repo.execute("update items set merged_at = null, live_at = null where id = ?", (s["pr"],))
    await autofile.run(repo, now=NOW, mode="suggest")
    w = bearer(await add_token(repo, name="writer", scopes="read,write"))
    r = bearer(await add_token(repo, name="reader", scopes="read"))
    return app, repo, s, w, r


async def test_get_lists_suggestions(make_app, client_for):
    app, repo, s, w, r = await world(make_app)
    async with client_for(app) as c:
        res = await c.get("/api/filing-suggestions", headers=r)
        assert res.status_code == 200
        body = res.json()
        assert set(body) == {"items", "tasks", "questions", "auto", "proposals"}
        top = next(x for x in body["items"] if x["item_id"] == s["pr"] and x["rank"] == 1)
        assert (top["target_key"], top["sure"], top["project_key"]) == ("DEMO-12", True, "DEMO")
        assert [x["task_key"] for x in body["tasks"]] == ["DEMO-12"]
        res = await c.get("/api/filing-suggestions?project=NOPE", headers=r)
        assert res.json() == {"items": [], "tasks": [], "questions": [], "auto": [], "proposals": []}


async def test_accept_dismiss_undo_routes(make_app, client_for):
    app, repo, s, w, r = await world(make_app)
    rows = await repo.query("select id, subject_type, rank from filing_suggestions where state = 'open'")
    item_id = next(x["id"] for x in rows if x["subject_type"] == "item" and x["rank"] == 1)
    task_id = next(x["id"] for x in rows if x["subject_type"] == "task")
    async with client_for(app) as c:
        assert (await c.post(f"/api/filing-suggestions/{item_id}/accept", headers={**r, **JSON})).status_code == 403
        assert (await c.post(f"/api/filing-suggestions/{item_id}/accept", headers=w)).status_code == 415
        res = await c.post(f"/api/filing-suggestions/{item_id}/accept", headers={**w, **JSON})
        assert res.status_code == 200 and res.json()["state"] == "accepted"
        assert (await c.post(f"/api/filing-suggestions/{item_id}/accept", headers={**w, **JSON})).status_code == 409
        res = await c.post(f"/api/filing-suggestions/{task_id}/dismiss", headers={**w, **JSON})
        assert res.status_code == 200 and res.json()["state"] == "dismissed"
        assert (await c.post("/api/filing-suggestions/999/dismiss", headers={**w, **JSON})).status_code == 404
        assert (await c.post(f"/api/filing-suggestions/{task_id}/undo", headers={**w, **JSON})).status_code == 409
    assert (await repo.first("select decided_by from filing_suggestions where id = ?", (item_id,)))["decided_by"] == \
        "writer"


async def test_undo_route(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW + 1000)
    s = await seed(repo)
    await autofile.run(repo, now=NOW, mode="auto")
    w = bearer(await add_token(repo, name="writer", scopes="read,write"))
    rec = await repo.first("select id from filing_suggestions where state = 'auto' and subject_type = 'item'")
    async with client_for(app) as c:
        listed = (await c.get("/api/filing-suggestions", headers=w)).json()["auto"]
        assert rec["id"] in [a["id"] for a in listed]
        res = await c.post(f"/api/filing-suggestions/{rec['id']}/undo", headers={**w, **JSON})
        assert res.status_code == 200 and res.json()["state"] == "undone"
    assert (await repo.first("select filing from items where id = ?", (s["pr"],)))["filing"] == "unfiled"
