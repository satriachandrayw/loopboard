"""Evidence in the reads: task views, task and epic detail, GET /api/evidence (docs/design-lifecycle-evidence.md)."""
from loopboard import evidence
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, ask, mk_epic, mk_item, mk_task
from tests.test_writes import req


async def doc(repo, subject_type, subject_id, role, ref=None, writer="hermes"):
    await repo.execute(
        "insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
        "values (?, ?, 'note', ?, ?, ?, ?, 5)", (subject_type, subject_id, ref or f"notes/{role}.md", role, role, writer))


async def key_of(repo, task_id):
    return (await repo.first("select key from tasks where id = ?", (task_id,)))["key"]


async def seed(repo) -> dict:
    """DEMO (has a github item): Backlog epic DEMO-E1 with A (no links); DEMO-E2 with design and plan, holding B
    (ready, a tracker issue) and F (the owner's, in progress through a blocked issue); C (no epic, in progress,
    only a draft PR), D (no epic, agent done and unconfirmed, no links), E (a decision). OPS (no repo): a Backlog
    epic holding G (no links)."""
    e1 = await mk_epic(repo, key="DEMO-E1", manual="backlog", board="backlog", waiting_on="agent:a")
    e2 = await mk_epic(repo, key="DEMO-E2", waiting_on="agent:a")
    await doc(repo, "epic", e2, "design", "designs/Checkout - Design.md")
    await doc(repo, "epic", e2, "plan", "plans/Checkout - Plan.md")
    a = await mk_task(repo, epic_id=e1, summary="A", last=NOW - 50)
    b = await mk_task(repo, epic_id=e2, summary="B", last=NOW - 40)
    await mk_item(repo, "acme/app#1", source="github-issues", cat="todo", task_id=b, filing="epic", epic_id=e2,
                  last=NOW - 40)
    f = await mk_task(repo, epic_id=e2, summary="F", owner="human:owner", last=NOW - 30)
    await mk_item(repo, "acme/app#2", source="github-issues", cat="blocked", task_id=f, filing="epic", epic_id=e2,
                  last=NOW - 30)
    pid = (await repo.first("select id from projects where key = 'DEMO'"))["id"]
    c = await mk_task(repo, project_id=pid, summary="C", last=NOW - 20)
    await mk_item(repo, "acme/app#3", source="github", cat="in_progress", task_id=c, filing="standalone",
                  project_id=pid, last=NOW - 20)
    d = await mk_task(repo, project_id=pid, summary="D", status="done", last=NOW - 10)
    e = await mk_task(repo, project_id=pid, summary="E", last=NOW - 5)
    await ask(repo, await key_of(repo, e), question="Ship it?", answer_how="Reply yes.", reply_code="D-1")
    ops = await mk_epic(repo, key="OPS-E1", project="OPS", manual="backlog", board="backlog", waiting_on="agent:a")
    g = await mk_task(repo, epic_id=ops, summary="G", last=NOW - 60)
    return {n: await key_of(repo, i) for n, i in zip("ABCDEFG", (a, b, c, d, e, f, g))}


async def world(make_app, **kw):
    app, repo = make_app(clock=lambda: NOW, **kw)
    keys = await seed(repo)
    h = bearer(await add_token(repo, name="ro", scopes="read"))
    return app, repo, h, keys


async def get(client_for, app, h, path):
    r = await req(client_for, app, h, "GET", path)
    assert r.status_code == 200, (path, r.text)
    return r.json()


def by_key(rows):
    return {r["key"]: r for r in rows}


async def test_evidence_route_counts(make_app, client_for):
    app, repo, h, k = await world(make_app)
    out = await get(client_for, app, h, "/api/evidence")
    assert out["counts"] == {"backlog": 1, "ready": 0, "in_progress": 1, "review": 1}
    assert [(r["key"], r["stage"], r["missing"]) for r in out["rows"]] == [
        (k["A"], "backlog", ["tracker"]),
        (k["C"], "in_progress", ["tracker", "design_or_plan", "agent"]),
        (k["D"], "review", ["tracker", "design_or_plan", "pr_or_artifact"]),
    ]
    c = by_key(out["rows"])[k["C"]]
    assert c == {"key": k["C"], "summary": "C", "project_key": "DEMO", "epic_key": None, "stage": "in_progress",
                 "owner": "owner", "waiting_on": "agent:a", "missing": ["tracker", "design_or_plan", "agent"],
                 "labels": [evidence.LABELS[r] for r in ("tracker", "design_or_plan", "agent")], "since": NOW - 20}
    assert by_key(out["rows"])[k["A"]]["epic_key"] == "DEMO-E1"


async def test_evidence_route_filters(make_app, client_for):
    app, repo, h, k = await world(make_app)

    async def keys(q):
        return [r["key"] for r in (await get(client_for, app, h, f"/api/evidence?{q}"))["rows"]]

    assert await keys("project=OPS") == []
    assert await keys("project=DEMO") == [k["A"], k["C"], k["D"]]
    assert await keys("project=NOPE") == []
    assert await keys("stage=review") == [k["D"]]
    assert await keys("fixer=human") == []
    assert await keys("fixer=agent") == [k["A"], k["C"], k["D"]]
    for bad in ("stage=done", "fixer=owner"):
        assert (await req(client_for, app, h, "GET", f"/api/evidence?{bad}")).status_code == 422
    # the counts follow the project and fixer filters, not the stage filter
    assert (await get(client_for, app, h, "/api/evidence?stage=review"))["counts"] == {
        "backlog": 1, "ready": 0, "in_progress": 1, "review": 1}
    assert (await get(client_for, app, h, "/api/evidence?fixer=human"))["counts"] == {
        "backlog": 0, "ready": 0, "in_progress": 0, "review": 0}
    # a gap on the owner's own task lists under fixer=human
    await repo.execute("update tasks set owner = 'human:owner' where key = ?", (k["C"],))
    assert await keys("fixer=human") == [k["C"]]
    assert (await get(client_for, app, h, "/api/evidence?fixer=human"))["rows"][0]["missing"] == [
        "tracker", "design_or_plan"]


async def test_evidence_route_needs_read(make_app, client_for):
    app, repo, h, k = await world(make_app)
    ing = bearer(await add_token(repo, name="ing", scopes="ingest", source="kanban"))
    assert (await req(client_for, app, ing, "GET", "/api/evidence")).status_code == 403
    assert (await req(client_for, app, {}, "GET", "/api/evidence")).status_code == 401


async def test_evidence_route_skips_decisions(make_app, client_for):
    app, repo, h, k = await world(make_app)
    out = await get(client_for, app, h, "/api/evidence")
    assert k["E"] not in by_key(out["rows"])
    t = await get(client_for, app, h, f"/api/tasks/{k['E']}")
    assert t["evidence_missing"] == [] and t["evidence"] is None


async def test_evidence_route_skips_canceled_epics(make_app, client_for):
    app, repo, h, k = await world(make_app)
    e = await mk_epic(repo, key="DEMO-E3", manual="canceled", board="canceled", waiting_on="agent:a")
    await mk_task(repo, epic_id=e, summary="dropped")
    assert [r["key"] for r in (await get(client_for, app, h, "/api/evidence"))["rows"]] == [k["A"], k["C"], k["D"]]


async def test_evidence_since(make_app, client_for):
    app, repo, h, k = await world(make_app, evidence_since=2)  # every seeded task has created_at 1
    out = await get(client_for, app, h, "/api/evidence")
    assert [(r["key"], r["missing"]) for r in out["rows"]] == [(k["C"], ["agent"]), (k["D"], ["pr_or_artifact"])]
    t = await get(client_for, app, h, f"/api/tasks/{k['A']}")
    assert t["evidence"]["exempt"] == [{"rule": "tracker", "why": "before_rules"}]


async def test_evidence_since_from_env(make_app, client_for):
    from loopboard.app import parse_since

    assert parse_since("1765500000") == 1765500000
    for v in ("", "  ", "soon", "-5", None):
        assert parse_since(v) is None


async def test_task_detail_evidence(make_app, client_for):
    app, repo, h, k = await world(make_app)
    d = await get(client_for, app, h, f"/api/tasks/{k['D']}")
    assert d["evidence"] == {"stage": "review", "missing": ["tracker", "design_or_plan", "pr_or_artifact"],
                             "checks": [{"rule": r, "ok": False}
                                        for r in ("tracker", "design_or_plan", "pr_or_artifact")],
                             "exempt": []}
    assert d["evidence_missing"] == d["evidence"]["missing"]
    assert (d["docs"], d["epic_docs"], d["work_kind"]) == ([], [], None)
    b = await get(client_for, app, h, f"/api/tasks/{k['B']}")
    assert [(x["role"], x["ref"], x["kind"], x["title"], x["added_by"]) for x in b["epic_docs"]] == [
        ("design", "designs/Checkout - Design.md", "note", "design", "hermes"),
        ("plan", "plans/Checkout - Plan.md", "note", "plan", "hermes")]
    assert b["docs"] == [] and b["work_kind"] is None
    assert b["evidence"]["checks"][1] == {"rule": "design_or_plan", "ok": True, "ref": "designs/Checkout - Design.md",
                                          "from": "epic"}
    f = await get(client_for, app, h, f"/api/tasks/{k['F']}")
    assert f["evidence"]["exempt"] == [{"rule": "agent", "why": "owner_work"}] and f["evidence"]["missing"] == []
    g = await get(client_for, app, h, f"/api/tasks/{k['G']}")
    assert g["evidence"] == {"stage": "backlog", "missing": [], "checks": [],
                             "exempt": [{"rule": "tracker", "why": "no_repo"}]}


async def test_task_detail_epic_docs(make_app, client_for):
    app, repo, h, k = await world(make_app)
    c = await get(client_for, app, h, f"/api/tasks/{k['C']}")
    assert c["epic_docs"] == [] and c["epic_key"] is None
    e = await get(client_for, app, h, "/api/epics/DEMO-E2")
    assert [x["role"] for x in e["docs"]] == ["design", "plan"]
    assert (await get(client_for, app, h, "/api/epics/DEMO-E1"))["docs"] == []
    assert {t["key"]: t["evidence_missing"] for t in e["tasks"]} == {k["B"]: [], k["F"]: []}


async def test_task_docs_are_the_tasks_own(make_app, client_for):
    app, repo, h, k = await world(make_app)
    tid = (await repo.first("select id from tasks where key = ?", (k["D"],)))["id"]
    await doc(repo, "task", tid, "artifact", "https://acme.test/render")
    await doc(repo, "task", tid + 100, "plan")  # another task's link
    d = await get(client_for, app, h, f"/api/tasks/{k['D']}")
    assert [x["ref"] for x in d["docs"]] == ["https://acme.test/render"]
    assert d["evidence"]["missing"] == ["tracker", "design_or_plan"]


async def test_board_card_evidence_missing(make_app, client_for):
    app, repo, h, k = await world(make_app)
    board = await get(client_for, app, h, "/api/projects/DEMO/tasks")
    cards = {t["key"]: t for lane in board["lanes"] for col in lane["tasks"].values() for t in col}
    assert cards[k["C"]]["evidence_missing"] == ["tracker", "design_or_plan", "agent"]
    assert cards[k["B"]]["evidence_missing"] == [] and cards[k["F"]]["evidence_missing"] == []
    assert cards[k["A"]]["evidence_missing"] == ["tracker"]
    assert list(cards[k["C"]])[list(cards[k["C"]]).index("links_summary") + 1] == "evidence_missing"
    # a write returns the same card
    w = bearer(await add_token(repo, name="w", scopes="read,write"))
    r = await req(client_for, app, w, "PATCH", f"/api/tasks/{k['C']}", {"priority": "high"})
    assert r.status_code == 200 and r.json()["evidence_missing"] == ["tracker", "design_or_plan", "agent"]


async def test_work_kind_other_needs_artifact(make_app, client_for):
    app, repo, h, k = await world(make_app)
    await repo.execute("update tasks set work_kind = 'other' where key = ?", (k["D"],))
    d = await get(client_for, app, h, f"/api/tasks/{k['D']}")
    assert d["work_kind"] == "other" and d["evidence"]["missing"][-1] == "artifact"


async def test_an_epic_says_itself_that_it_is_a_collection(make_app, client_for):
    app, repo, h, k = await world(make_app)
    w = bearer(await add_token(repo, name="w", scopes="read,write"))
    e = await mk_epic(repo, key="DEMO-E3", waiting_on="agent:a")
    t = await key_of(repo, await mk_task(repo, epic_id=e, summary="Small fix"))

    async def gaps():
        rows = by_key((await get(client_for, app, h, "/api/evidence"))["rows"])
        epics = {r["ref"]: r["missing"] for r in (await get(client_for, app, h, "/api/format?kind=epic"))["rows"]}
        return rows[t]["missing"], "design_or_plan" in epics.get("DEMO-E3", [])

    assert await gaps() == (["tracker", "design_or_plan"], True)
    assert "collection" not in (await get(client_for, app, h, "/api/epics/DEMO-E3"))["epic"]
    r = await req(client_for, app, w, "PATCH", "/api/epics/DEMO-E3", {"collection": True})
    assert r.status_code == 200, r.text
    assert await gaps() == (["tracker"], False)
    d = await get(client_for, app, h, f"/api/tasks/{t}")
    assert d["evidence_missing"] == ["tracker"] and d["evidence"]["exempt"] == [{"rule": "design_or_plan", "why": "collection"}]
    page = await get(client_for, app, h, "/api/epics/DEMO-E3")
    assert page["epic"]["collection"] is True and "design_or_plan" not in page["epic"]["format_missing"]
    for off in (False, None):
        await req(client_for, app, w, "PATCH", "/api/epics/DEMO-E3", {"collection": True})
        assert (await req(client_for, app, w, "PATCH", "/api/epics/DEMO-E3", {"collection": off})).status_code == 200
        assert await gaps() == (["tracker", "design_or_plan"], True)
    body = {"title": "Fixes", "goal": "Small things work.", "waiting_on": "agent:a", "collection": True}
    made = (await req(client_for, app, w, "POST", "/api/projects/DEMO/epics", body)).json()
    assert (await repo.first("select collection from epics where key = ?", (made["key"],)))["collection"] == 1
