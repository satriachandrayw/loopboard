"""PUT /api/doc-links: one writer's design, plan and artifact links on a task or epic."""
import json

from tests.test_auth import add_token, bearer
from tests.test_task_writes import mk_task, world
from tests.test_writes import req

DESIGN = {"kind": "note", "ref": "designs/Checkout - Design.md", "title": "Checkout - Design", "role": "design"}
PLAN = {"kind": "url", "ref": "https://acme.test/plan", "title": "Checkout plan", "role": "plan"}


async def docs_world(make_app, client_for):
    app, repo, h, hh = await world(make_app, client_for)
    await mk_task(client_for, app, h)  # DEMO-1
    a = bearer(await add_token(repo, name="writer-a", scopes="docs"))
    b = bearer(await add_token(repo, name="writer-b", scopes="docs,read"))
    return app, repo, a, b


async def put(client_for, app, h, subject, links):
    return await req(client_for, app, h, "PUT", "/api/doc-links", {"subject": subject, "links": links})


async def rows(repo):
    return await repo.query("select subject_type, subject_id, kind, ref, title, role, added_by, added_at "
                            "from doc_links order by id")


async def doc_events(repo):
    out = await repo.query("select * from events where kind = 'doc_links.replaced' order by id")
    return [{**e, "payload": json.loads(e["payload"])} for e in out]


async def test_put_doc_links_task(make_app, client_for):
    app, repo, a, _ = await docs_world(make_app, client_for)
    r = await put(client_for, app, a, "DEMO-1", [DESIGN, PLAN])
    assert r.status_code == 200, r.text
    task = await repo.first("select id from tasks where key = 'DEMO-1'")
    assert [(x["subject_type"], x["subject_id"], x["role"], x["ref"], x["added_by"]) for x in await rows(repo)] == [
        ("task", task["id"], "design", DESIGN["ref"], "writer-a"), ("task", task["id"], "plan", PLAN["ref"], "writer-a")]
    body = r.json()
    assert body["subject"] == "DEMO-1"
    assert [(x["role"], x["kind"], x["ref"], x["title"], x["added_by"]) for x in body["links"]] == [
        ("design", "note", DESIGN["ref"], DESIGN["title"], "writer-a"),
        ("plan", "url", PLAN["ref"], PLAN["title"], "writer-a")]


async def test_put_doc_links_epic(make_app, client_for):
    app, repo, a, _ = await docs_world(make_app, client_for)
    r = await put(client_for, app, a, "DEMO-E1", [DESIGN])
    assert r.status_code == 200, r.text
    epic = await repo.first("select id from epics where key = 'DEMO-E1'")
    assert [(x["subject_type"], x["subject_id"]) for x in await rows(repo)] == [("epic", epic["id"])]
    assert (await doc_events(repo))[0]["subject_type"] == "epic"


async def test_put_replaces_only_own_links(make_app, client_for):
    app, repo, a, b = await docs_world(make_app, client_for)
    assert (await put(client_for, app, a, "DEMO-1", [DESIGN])).status_code == 200
    assert (await put(client_for, app, b, "DEMO-1", [PLAN])).status_code == 200
    r = await put(client_for, app, a, "DEMO-1", [])
    assert r.status_code == 200 and r.json()["links"] == []
    assert [(x["role"], x["added_by"]) for x in await rows(repo)] == [("plan", "writer-b")]
    # a link another writer already holds stays theirs; it is not duplicated
    r = await put(client_for, app, a, "DEMO-1", [PLAN, DESIGN])
    assert [(x["role"], x["added_by"]) for x in await rows(repo)] == [("plan", "writer-b"), ("design", "writer-a")]
    assert [x["role"] for x in r.json()["links"]] == ["design"]
    # the event names only what this writer added: B's plan was not added by A
    assert (await doc_events(repo))[-1]["payload"] == {"writer": "writer-a", "added": [DESIGN["ref"]], "removed": []}


async def test_put_is_idempotent(make_app, client_for):
    app, repo, a, _ = await docs_world(make_app, client_for)
    await put(client_for, app, a, "DEMO-1", [DESIGN, PLAN])
    first = await rows(repo)
    r = await put(client_for, app, a, "DEMO-1", [DESIGN, PLAN, DESIGN])
    assert r.status_code == 200 and len(r.json()["links"]) == 2
    assert await rows(repo) == first
    evs = await doc_events(repo)
    assert len(evs) == 2 and evs[1]["payload"] == {"writer": "writer-a", "added": [], "removed": []}


async def test_put_doc_links_scopes(make_app, client_for):
    app, repo, a, _ = await docs_world(make_app, client_for)
    read = bearer(await add_token(repo, name="reader", scopes="read"))
    ingest = bearer(await add_token(repo, name="ing", scopes="ingest", source="kanban"))
    write = bearer(await add_token(repo, name="writer", scopes="read,write"))
    assert (await put(client_for, app, read, "DEMO-1", [DESIGN])).status_code == 403
    assert (await put(client_for, app, ingest, "DEMO-1", [DESIGN])).status_code == 403
    assert (await put(client_for, app, write, "DEMO-1", [DESIGN])).status_code == 403
    assert (await put(client_for, app, {}, "DEMO-1", [DESIGN])).status_code == 401
    r = await put(client_for, app, a, "DEMO-99", [DESIGN])
    assert r.status_code == 404 and "DEMO-99" in r.text
    assert (await put(client_for, app, a, "DEMO-E9", [DESIGN])).status_code == 404
    assert (await put(client_for, app, a, "DEMO-1", [{**DESIGN, "role": "idea"}])).status_code == 422
    assert (await put(client_for, app, a, "DEMO-1", [{**DESIGN, "ref": "../x.md"}])).status_code == 422
    assert await rows(repo) == []


async def test_put_doc_links_event(make_app, client_for):
    app, repo, a, _ = await docs_world(make_app, client_for)
    await put(client_for, app, a, "DEMO-1", [DESIGN, PLAN])
    await put(client_for, app, a, "DEMO-1", [PLAN])
    task = await repo.first("select id from tasks where key = 'DEMO-1'")
    evs = await doc_events(repo)
    assert [(e["subject_type"], e["subject_id"], e["actor"], e["payload"]) for e in evs] == [
        ("task", task["id"], "writer-a", {"writer": "writer-a", "added": [DESIGN["ref"], PLAN["ref"]], "removed": []}),
        ("task", task["id"], "writer-a", {"writer": "writer-a", "added": [], "removed": [DESIGN["ref"]]}),
    ]


async def test_put_doc_links_merged_key_resolves_to_survivor(make_app, client_for):
    app, repo, a, _ = await docs_world(make_app, client_for)
    owner = bearer(await add_token(repo, name="o", scopes="read,write"))
    await mk_task(client_for, app, owner)  # DEMO-2
    assert (await req(client_for, app, owner, "POST", "/api/tasks/DEMO-1/merge", {"into": "DEMO-2"})).status_code == 200
    r = await put(client_for, app, a, "DEMO-1", [DESIGN])
    assert r.status_code == 200 and r.json()["subject"] == "DEMO-2"
    survivor = await repo.first("select id from tasks where key = 'DEMO-2'")
    assert [x["subject_id"] for x in await rows(repo)] == [survivor["id"]]
