from pathlib import Path

from tests.test_auth import NOW, access_app, add_token, bearer, claims, sign
from tests.test_reads import mk_epic, mk_task
from tests.test_reads_decisions import mk_decision

DOC = Path(__file__).resolve().parents[2] / "docs" / "api.md"
ROW_KEYS = {"reply_code", "status", "status_at", "task_key", "epic_key", "link_how", "target", "answer",
            "answered_by", "answered_via", "outcome_evidence", "updated_at",
            # where it was asked (loopboard#58): the Hermes router sends an Orca ask's answer there
            "asked_kind", "asked_name", "asked_ref"}


async def get(client_for, app, h, path):
    async with client_for(app) as c:
        return await c.get(path, headers=h)


async def put_link(client_for, app, h, code, body):
    async with client_for(app) as c:
        return await c.put(f"/api/decisions/{code}/link", json=body, headers=h)


def owner():
    return {"Cf-Access-Jwt-Assertion": sign(claims())}


async def reader(repo):
    return bearer(await add_token(repo, name="ro", scopes="read"))


async def test_mirror_requires_read_scope(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    assert (await get(client_for, app, {}, "/api/decisions")).status_code == 401
    ing = bearer(await add_token(repo, name="i", scopes="ingest", source="kanban"))
    assert (await get(client_for, app, ing, "/api/decisions")).status_code == 403
    assert (await get(client_for, app, await reader(repo), "/api/decisions")).status_code == 200


async def test_mirror_row_shape_and_every_status(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    for n, status in enumerate(("open", "answered", "picked_up", "done", "failed", "moot", "expired", "dropped")):
        await mk_decision(repo, f"c{n}", task_id=t if n == 0 else None, status=status, at=10 + n)
    r = await get(client_for, app, await reader(repo), "/api/decisions")
    body = r.json()
    assert [d["status"] for d in body["decisions"]] == [
        "open", "answered", "picked_up", "done", "failed", "moot", "expired", "dropped"]
    assert body["cursor"] == 8 and set(body.keys()) == {"decisions", "cursor"}
    first = body["decisions"][0]
    assert set(first) == ROW_KEYS and (first["task_key"], first["epic_key"]) == ("DEMO-1", "DEMO-E1")
    assert body["decisions"][1]["task_key"] is None and isinstance(first["updated_at"], int)


async def test_mirror_since_cursor_and_limit(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await mk_epic(repo)
    for n in range(5):
        await mk_decision(repo, f"c{n}", at=100 + n)
    h = await reader(repo)
    body = (await get(client_for, app, h, "/api/decisions?limit=2")).json()
    assert [d["reply_code"] for d in body["decisions"]] == ["c0", "c1"] and body["cursor"] == 2
    body = (await get(client_for, app, h, f"/api/decisions?since={body['cursor']}&limit=2")).json()
    assert [d["reply_code"] for d in body["decisions"]] == ["c2", "c3"] and body["cursor"] == 4
    body = (await get(client_for, app, h, "/api/decisions?since=4")).json()
    assert [d["reply_code"] for d in body["decisions"]] == ["c4"] and body["cursor"] == 5
    body = (await get(client_for, app, h, "/api/decisions?since=5")).json()
    assert body == {"decisions": [], "cursor": 5}
    body = (await get(client_for, app, h, "/api/decisions?since=77")).json()
    assert body == {"decisions": [], "cursor": 77}  # the cursor holds at since when nothing is new
    for bad in ("since=-1", "limit=0", "limit=201", "since=x"):
        assert (await get(client_for, app, h, f"/api/decisions?{bad}")).status_code == 422


async def test_mirror_cursor_no_skip_on_equal_updated_at(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await mk_epic(repo)
    for n in range(201):
        await mk_decision(repo, f"c{n:03d}", at=500)  # one updated_at for all
    h = await reader(repo)
    first = (await get(client_for, app, h, "/api/decisions?limit=200")).json()
    assert len(first["decisions"]) == 200
    second = (await get(client_for, app, h, f"/api/decisions?since={first['cursor']}&limit=200")).json()
    codes = [d["reply_code"] for d in first["decisions"] + second["decisions"]]
    assert len(codes) == 201 and sorted(codes) == [f"c{n:03d}" for n in range(201)]
    assert len(set(codes)) == 201
    assert (await get(client_for, app, h, f"/api/decisions?since={second['cursor']}")).json()["decisions"] == []


async def test_mirror_unsorted_holds_only_no_project_no_task_rows(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await mk_decision(repo, "linked", task_id=t)
    await mk_decision(repo, "project-only")
    for n, code in enumerate(("loose-1", "loose-2")):
        await mk_decision(repo, code, at=20 + n)
        await repo.execute("update decisions set project_id = null where reply_code = ?", (code,))
    body = (await get(client_for, app, await reader(repo), "/api/decisions?unsorted=1&since=999")).json()
    assert list(body) == ["decisions", "total"] and body["total"] == 2
    assert [d["reply_code"] for d in body["decisions"]] == ["loose-2", "loose-1"]
    assert body["decisions"][0]["project_key"] is None and "events" in body["decisions"][0]


async def seed_unsorted(repo, n):
    await mk_epic(repo)
    for k in range(n):
        await mk_decision(repo, f"u-{k:02d}", at=100 + k)
        await repo.execute("update decisions set project_id = null where reply_code = ?", (f"u-{k:02d}",))


async def test_unsorted_reports_total_and_pages_without_overlap(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed_unsorted(repo, 25)
    h = await reader(repo)
    first = (await get(client_for, app, h, "/api/decisions?unsorted=1&limit=20")).json()
    second = (await get(client_for, app, h, "/api/decisions?unsorted=1&limit=20&offset=20")).json()
    assert first["total"] == second["total"] == 25
    assert (len(first["decisions"]), len(second["decisions"])) == (20, 5)
    a = [d["reply_code"] for d in first["decisions"]]
    b = [d["reply_code"] for d in second["decisions"]]
    assert not set(a) & set(b) and b == ["u-04", "u-03", "u-02", "u-01", "u-00"]


async def test_unsorted_offset_past_the_end_is_empty_with_total(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed_unsorted(repo, 3)
    body = (await get(client_for, app, await reader(repo), "/api/decisions?unsorted=1&offset=50")).json()
    assert body == {"decisions": [], "total": 3}


async def test_unsorted_limit_is_capped_and_offset_refused_below_zero(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    h = await reader(repo)
    for q in ("limit=201", "limit=0", "offset=-1"):
        assert (await get(client_for, app, h, f"/api/decisions?unsorted=1&{q}")).status_code == 422, q


async def test_unsorted_rows_carry_asked_at_from_created_at(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed_unsorted(repo, 1)
    await repo.execute("update decisions set created_at = 77, status_at = 99")
    [d] = (await get(client_for, app, await reader(repo), "/api/decisions?unsorted=1")).json()["decisions"]
    assert (d["asked_at"], d["status_at"]) == (77, 99)


async def test_filing_is_access_only(make_app, client_for):
    app, repo = access_app(make_app)
    await mk_epic(repo)
    await mk_decision(repo, "D-1")
    write = bearer(await add_token(repo, name="w", scopes="write,read,ingest"))
    for h in (write, await reader(repo)):
        r = await put_link(client_for, app, h, "D-1", {"project_key": "DEMO"})
        assert r.status_code == 403
    assert (await put_link(client_for, app, {}, "D-1", {"project_key": "DEMO"})).status_code == 401
    assert (await repo.first("select count(*) as n from decision_events"))["n"] == 0
    assert (await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO"})).status_code == 200


async def test_filing_moves_the_row_into_the_project_log_with_one_event(make_app, client_for):
    app, repo = access_app(make_app)
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await mk_decision(repo, "D-1", question="Ship it?")
    await repo.execute("update decisions set project_id = null where reply_code = 'D-1'")
    h = await reader(repo)
    assert (await get(client_for, app, h, "/api/projects/DEMO/decisions")).json() == {"decisions": []}
    seq = (await repo.first("select seq from decisions"))["seq"]

    r = await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-1"})
    assert r.status_code == 200
    out = r.json()
    assert (out["project_key"], out["task_key"], out["link_how"], out["question"]) == (
        "DEMO", "DEMO-1", "manual", "Ship it?")
    [ev] = [x for x in out["events"] if x["kind"] == "decision.linked"]
    assert ev["actor"] == "owner@example.com"
    assert ev["payload"] == {"from": {"project": None, "task": None, "link_how": "project"},
                             "to": {"project": "DEMO", "task": "DEMO-1", "link_how": "manual"},
                             "who": "owner@example.com"}
    log = (await get(client_for, app, h, "/api/projects/DEMO/decisions")).json()["decisions"]
    assert [d["reply_code"] for d in log] == ["D-1"]
    assert (await repo.first("select seq from decisions"))["seq"] > seq  # the mirror sees the change
    mirror = (await get(client_for, app, h, f"/api/decisions?since={seq}")).json()
    assert mirror["decisions"][0]["link_how"] == "manual" and mirror["decisions"][0]["task_key"] == "DEMO-1"

    # The same target again: no second event, no change of sequence.
    seq = (await repo.first("select seq from decisions"))["seq"]
    r = await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-1"})
    assert r.status_code == 200
    assert (await repo.first("select count(*) as n from decision_events where kind = 'decision.linked'"))["n"] == 1
    assert (await repo.first("select seq from decisions"))["seq"] == seq
    # The ADR fields are untouched.
    d = await repo.first("select * from decisions")
    assert (d["question"], d["status"], d["answer"]) == ("Ship it?", "open", None)


async def test_filing_to_an_epic_and_errors(make_app, client_for):
    app, repo = access_app(make_app)
    await mk_epic(repo)
    await mk_decision(repo, "D-1")
    r = await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "task_key": "DEMO-E1"})
    assert r.status_code == 200 and r.json()["epic_key"] == "DEMO-E1" and r.json()["task_key"] is None
    assert (await put_link(client_for, app, owner(), "NOPE", {"project_key": "DEMO"})).status_code == 404
    assert (await put_link(client_for, app, owner(), "D-1", {"project_key": "OTHER"})).status_code == 422
    assert (await put_link(client_for, app, owner(), "D-1",
                           {"project_key": "DEMO", "task_key": "DEMO-9"})).status_code == 422
    assert (await put_link(client_for, app, owner(), "D-1", {"project_key": "bad"})).status_code == 422
    assert (await put_link(client_for, app, owner(), "D-1", {"project_key": "DEMO", "x": 1})).status_code == 422


async def test_project_log_filters_and_order(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await mk_epic(repo)
    rows = (("a", "open", 10, "Ship the alpha?", None), ("b", "answered", 20, "Which colour?", "blue"),
            ("c", "done", 30, "Cut the beta?", "yes"), ("d", "failed", 40, "Tune it?", "no"),
            ("e", "expired", 50, "Stale?", None), ("f", "dropped", 60, "Gone?", None), ("g", "moot", 70, "Moot?", None))
    for code, status, at, q, answer in rows:
        await mk_decision(repo, code, status=status, at=at, question=q, answer=answer)
    h = await reader(repo)

    async def codes(qs=""):
        r = await get(client_for, app, h, f"/api/projects/DEMO/decisions{qs}")
        assert r.status_code == 200
        return [d["reply_code"] for d in r.json()["decisions"]]

    assert await codes() == ["g", "f", "e", "d", "c", "b", "a"]
    assert await codes("?status=decided") == ["d", "c", "b"]
    assert await codes("?status=unanswered") == ["f", "e", "a"]
    assert await codes("?status=moot") == ["g"]
    assert await codes("?q=beta") == ["c"]
    assert await codes("?q=blue") == ["b"]
    assert await codes("?q=100%25") == []  # % is text, not a wildcard
    assert await codes("?before=40") == ["c", "b", "a"]
    assert await codes("?limit=2") == ["g", "f"]
    assert (await get(client_for, app, h, "/api/projects/NOPE/decisions")).status_code == 404
    assert (await get(client_for, app, h, "/api/projects/DEMO/decisions?status=weird")).status_code == 422
    assert (await get(client_for, app, h, "/api/projects/DEMO/decisions?limit=201")).status_code == 422
    ing = bearer(await add_token(repo, name="i", scopes="ingest", source="kanban"))
    assert (await get(client_for, app, ing, "/api/projects/DEMO/decisions")).status_code == 403


def test_docs_have_a_heading_per_decision_route():
    lines = DOC.read_text().splitlines()
    for heading in ("### GET /api/decisions", "### PUT /api/decisions/{reply_code}/link",
                    "### GET /api/projects/{project_key}/decisions"):
        assert heading in lines


async def test_closed_ask_without_project_is_listed_as_unsorted(make_app, client_for):
    from tests.test_ingest import post, setup
    from tests.test_ingest_decisions import ask_item

    app, repo, t = await setup(make_app, client_for)
    r = await post(client_for, app, t, [ask_item(project_key=None, status_category="done", waiting_on=None,
                                                 dec={"status": "dropped"})])
    assert r.status_code == 200, r.text
    h = await reader(repo)  # one read token per test: reader() names its token "ro"
    rows = (await get(client_for, app, h, "/api/decisions?unsorted=1")).json()["decisions"]
    assert [(d["reply_code"], d["status"], d["project_key"], d["task_key"]) for d in rows] == [
        ("c-1", "dropped", None, None)]
    mirror = (await get(client_for, app, h, "/api/decisions")).json()
    assert [d["reply_code"] for d in mirror["decisions"]] == ["c-1"] and mirror["cursor"] > 0
