"""A project's read-only context from its wiki hub (GitHub issue #42): stored from POST /api/ingest `contexts`,
read from GET /api/projects/{project_key}/context."""
import pytest

from tests.test_auth import add_token, bearer
from tests.test_ingest import CountingD1

NOW = 1_800_000_000

CTX = {
    "project_key": "DEMO",
    "hub": "projects/AcmeHub.md",
    "summary": "AcmeHub: a demo photo product.",
    "topics": [
        {"name": "AcmeHub - Payments", "path": "topics/AcmeHub - Payments.md", "line": "Customers pay first."},
        {"name": "AcmeHub - Missing Page", "path": None, "line": None},
    ],
}


@pytest.fixture
async def setup(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    for key, name in (("DEMO", "Demo app"), ("SAMPLE", "Sample")):
        await repo.execute("insert into projects(key,name,created_at) values(?,?,1)", (key, name))
    ingest = await add_token(repo, name="wiki-bot", scopes="ingest", source="wiki")
    read = await add_token(repo, name="reader", scopes="read")
    return app, repo, ingest, read


async def send(client_for, app, token, contexts, items=()):
    async with client_for(app) as c:
        return await c.post("/api/ingest", headers=bearer(token),
                            json={"source": "wiki", "items": list(items), "contexts": contexts})


async def get(client_for, app, token, key="DEMO"):
    async with client_for(app) as c:
        return await c.get(f"/api/projects/{key}/context", headers=bearer(token))


async def test_ingest_stores_a_context_and_the_project_reads_it(setup, client_for):
    app, repo, ingest, read = setup
    r = await send(client_for, app, ingest, [CTX])
    assert r.status_code == 200, r.text
    assert r.json()["contexts"] == 1 and r.json()["accepted"] == 0
    r = await get(client_for, app, read)
    assert r.status_code == 200
    assert r.json() == {"project": {"key": "DEMO", "name": "Demo app"}, "context": {
        "hub": "projects/AcmeHub.md", "summary": "AcmeHub: a demo photo product.",
        "topics": CTX["topics"], "source": "wiki", "synced_at": NOW}}


async def test_a_project_never_synced_reads_no_context(setup, client_for):
    app, repo, ingest, read = setup
    r = await get(client_for, app, read, "SAMPLE")
    assert r.status_code == 200
    assert r.json() == {"project": {"key": "SAMPLE", "name": "Sample"}, "context": None}


async def test_unknown_project_is_404(setup, client_for):
    app, repo, ingest, read = setup
    assert (await get(client_for, app, read, "NOPE")).status_code == 404


async def test_the_read_needs_the_read_scope(setup, client_for):
    app, repo, ingest, read = setup
    assert (await get(client_for, app, ingest)).status_code == 403


async def test_a_new_sync_replaces_the_context_and_its_time(setup, client_for, make_app):
    app, repo, ingest, read = setup
    await send(client_for, app, ingest, [CTX])
    app.state.clock = lambda: NOW + 900
    await send(client_for, app, ingest, [{"project_key": "DEMO", "hub": "projects/AcmeHub.md",
                                          "summary": None, "topics": []}])
    ctx = (await get(client_for, app, read)).json()["context"]
    assert ctx == {"hub": "projects/AcmeHub.md", "summary": None, "topics": [], "source": "wiki",
                   "synced_at": NOW + 900}
    assert (await repo.first("select count(*) as n from project_contexts"))["n"] == 1


async def test_a_project_with_no_hub_is_stored_empty(setup, client_for):
    app, repo, ingest, read = setup
    await send(client_for, app, ingest, [{"project_key": "SAMPLE"}])
    ctx = (await get(client_for, app, read, "SAMPLE")).json()["context"]
    assert ctx == {"hub": None, "summary": None, "topics": [], "source": "wiki", "synced_at": NOW}


async def test_unknown_project_key_rejects_the_whole_request(setup, client_for):
    app, repo, ingest, read = setup
    item = {"external_id": "w1", "title": "t", "status_category": "done",
            "last_activity_at": "2027-01-01T00:00:00Z", "project_key": "DEMO"}
    r = await send(client_for, app, ingest, [CTX, {"project_key": "NOPE"}], items=[item])
    assert r.status_code == 422 and "NOPE" in r.text
    assert (await repo.first("select count(*) as n from project_contexts"))["n"] == 0
    assert (await repo.first("select count(*) as n from items"))["n"] == 0


async def test_one_project_twice_is_422(setup, client_for):
    app, repo, ingest, read = setup
    r = await send(client_for, app, ingest, [CTX, CTX])
    assert r.status_code == 422 and "twice" in r.text


@pytest.mark.parametrize("bad", [
    {"hub": "/abs/AcmeHub.md"}, {"hub": "../AcmeHub.md"}, {"hub": "projects/AcmeHub.txt"},
    {"topics": [{"name": "T", "path": "topics/../x.md"}]}, {"topics": [{"name": ""}]},
    {"summary": "x" * 601}, {"topics": [{"name": "T", "line": "x" * 301}]},
    {"topics": [{"name": f"T{n}"} for n in range(31)]}, {"extra": 1}, {"topics": [{"name": "T", "url": "x"}]},
])
async def test_bad_contexts_are_422(setup, client_for, bad):
    app, repo, ingest, read = setup
    r = await send(client_for, app, ingest, [{**CTX, **bad}])
    assert r.status_code == 422, (bad, r.text)


async def test_an_items_only_ingest_answers_as_before(setup, client_for):
    app, repo, ingest, read = setup
    async with client_for(app) as c:
        r = await c.post("/api/ingest", headers=bearer(ingest), json={"source": "wiki", "items": []})
    assert r.status_code == 200 and "contexts" not in r.json()


async def test_the_read_hides_secret_text(setup, client_for):
    app, repo, ingest, read = setup
    leak = "Token ghp_" + "a" * 36 + " here."
    await send(client_for, app, ingest, [{**CTX, "summary": leak,
                                          "topics": [{"name": "T", "path": None, "line": leak}]}])
    ctx = (await get(client_for, app, read)).json()["context"]
    assert "ghp_" not in ctx["summary"] and "ghp_" not in ctx["topics"][0]["line"]


async def test_contexts_cost_a_bounded_number_of_d1_calls(setup, client_for):
    app, repo, ingest, read = setup
    for n in range(50):
        await repo.execute("insert into projects(key,name,created_at) values(?,?,1)", (f"P{n}", f"P{n}"))
    counter = CountingD1(repo.db)
    r = await send(client_for, app, ingest, [{**CTX, "project_key": f"P{n}"} for n in range(50)])
    assert r.json()["contexts"] == 50
    auth_calls = 2  # the token lookup and its last-used stamp, as on every request
    assert counter.calls <= auth_calls + 2, counter.calls
    counter.calls = 0
    assert (await get(client_for, app, read, "P7")).json()["context"]["summary"] == CTX["summary"]
    assert counter.calls <= auth_calls + 1, counter.calls
