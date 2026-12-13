import json

from tests.test_auth import access_app, add_token, bearer, claims, sign
from tests.test_reads import mk_epic
from tests.test_reads_decisions import mk_decision, mk_event

ANSWER_COLS = "answer, pick, answered_by, answered_at, answered_via"
KINDS = ("decision.delivered", "decision.too_late", "decision.picked_up", "decision.done", "decision.failed")


async def setup(make_app, status="answered"):
    app, repo = access_app(make_app)
    await mk_epic(repo)
    await mk_decision(repo, "D-1", status=status, options='["yes", "no"]', answer="yes" if status != "open" else None)
    if status != "open":
        await repo.execute("update decisions set pick = 'a', answered_by = 'human:owner', answered_at = 5, "
                           "answered_via = 'loopboard'")
    return app, repo


async def ack_h(repo, scopes="decision:ack"):
    return bearer(await add_token(repo, name="router", scopes=scopes))


async def ack(client_for, app, h, body, code="D-1"):
    async with client_for(app) as c:
        return await c.post(f"/api/decisions/{code}/events", json=body, headers=h)


async def get_one(client_for, app, h, code="D-1"):
    async with client_for(app) as c:
        return await c.get(f"/api/decisions/{code}", headers=h)


async def row(repo):
    return await repo.first("select * from decisions where reply_code = 'D-1'")


async def ev_count(repo):
    return (await repo.first("select count(*) as n from decision_events"))["n"]


async def test_get_one_decision_with_events_oldest_first(make_app, client_for):
    app, repo = await setup(make_app)
    d = (await row(repo))["id"]
    await mk_event(repo, d, 30, "decision.answered")
    await mk_event(repo, d, 20, "decision.created")
    before = await ev_count(repo), await row(repo)
    r = await get_one(client_for, app, bearer(await add_token(repo, scopes="read")))
    assert r.status_code == 200
    out = r.json()
    assert out["reply_code"] == "D-1" and out["options"] == ["yes", "no"] and out["pick"] == "a"
    assert [(e["at"], e["kind"]) for e in out["events"]] == [(20, "decision.created"), (30, "decision.answered")]
    assert set(out["events"][0]) == {"at", "actor", "via", "kind", "payload"}
    assert out["events"][0]["payload"] == {"x": 1}
    assert (await ev_count(repo), await row(repo)) == before


async def test_get_one_requires_read_scope_and_refuses_ingest(make_app, client_for):
    app, repo = await setup(make_app)
    h = bearer(await add_token(repo, name="ing", scopes="ingest", source="kanban"))
    assert (await get_one(client_for, app, h)).status_code == 403
    assert (await get_one(client_for, app, await ack_h(repo))).status_code == 403
    assert (await get_one(client_for, app, {})).status_code == 401
    owner = {"Cf-Access-Jwt-Assertion": sign(claims())}
    assert (await get_one(client_for, app, owner)).status_code == 200


async def test_get_one_unknown_code_is_404(make_app, client_for):
    app, repo = await setup(make_app)
    h = bearer(await add_token(repo, scopes="read"))
    assert (await get_one(client_for, app, h, "NOPE")).status_code == 404


async def test_ack_token_delivers_picks_up_and_finishes(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    r = await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": "sent"})
    assert r.status_code == 200 and r.json()["status"] == "answered"
    r = await ack(client_for, app, h, {"kind": "decision.picked_up", "target_status": "picked_up"})
    assert r.status_code == 200 and r.json()["status"] == "picked_up"
    r = await ack(client_for, app, h, {"kind": "decision.done", "evidence": "  merged  ", "target_status": "done"})
    assert r.status_code == 200
    out = r.json()
    assert (out["status"], out["outcome_evidence"]) == ("done", "merged")
    evs = await repo.query("select actor, via, kind from decision_events order by id")
    assert [(e["actor"], e["via"], e["kind"]) for e in evs] == [
        ("router", "api", "decision.delivered"), ("router", "api", "decision.picked_up"),
        ("router", "api", "decision.done")]


async def test_ack_failed_from_answered_needs_evidence(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    for body in ({"kind": "decision.failed"}, {"kind": "decision.failed", "evidence": "   "}):
        assert (await ack(client_for, app, h, body)).status_code == 422
    assert (await row(repo))["status"] == "answered" and await ev_count(repo) == 0
    r = await ack(client_for, app, h, {"kind": "decision.failed", "evidence": "boom"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["outcome_evidence"]) == ("failed", "boom")


async def test_evidence_over_500_chars_is_422(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    before = await row(repo)
    for kind in KINDS:
        assert (await ack(client_for, app, h, {"kind": kind, "evidence": "x" * 501})).status_code == 422
    assert await row(repo) == before and await ev_count(repo) == 0
    assert (await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": "x" * 500})).status_code == 200


async def test_ack_cannot_answer_reopen_or_change_answer_fields(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    before = await row(repo)
    bad = [{"kind": "decision.answered"}, {"kind": "decision.created"}, {"kind": "open"},
           {"kind": "decision.picked_up", "target_status": "open"},
           {"kind": "decision.picked_up", "target_status": "done"},
           {"kind": "decision.done", "evidence": "e", "target_status": "failed"},
           {"kind": "decision.delivered", "target_status": "picked_up"},
           {"kind": "decision.picked_up", "answer": "hack"}, {"kind": "decision.done", "evidence": "e", "pick": "b"},
           {"kind": "decision.delivered", "answered_by": "human:x"}, {}]
    for body in bad:
        assert (await ack(client_for, app, h, body)).status_code == 422, body
    assert await row(repo) == before and await ev_count(repo) == 0
    await ack(client_for, app, h, {"kind": "decision.done", "evidence": "ok"})
    after = await row(repo)
    for k in ("answer", "pick", "answered_by", "answered_at", "answered_via"):
        assert after[k] == before[k], k


async def test_open_decision_is_409_for_every_ack(make_app, client_for):
    app, repo = await setup(make_app, status="open")
    h = await ack_h(repo)
    before = await row(repo)
    for kind in KINDS:
        r = await ack(client_for, app, h, {"kind": kind, "evidence": "e"})
        assert r.status_code == 409, kind
        assert r.json()["error"] == "not_answered" and r.json()["decision"]["status"] == "open"
    assert await row(repo) == before and await ev_count(repo) == 0


async def test_delivered_on_a_done_decision_is_422(make_app, client_for):
    app, repo = await setup(make_app, status="done")
    h = await ack_h(repo)
    for body in ({"kind": "decision.delivered"}, {"kind": "decision.picked_up"},
                 {"kind": "decision.done", "evidence": "e"}, {"kind": "decision.failed", "evidence": "e"}):
        assert (await ack(client_for, app, h, body)).status_code == 422, body
    assert (await row(repo))["status"] == "done" and await ev_count(repo) == 0


async def test_picked_up_again_is_422_not_a_second_event(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    assert (await ack(client_for, app, h, {"kind": "decision.picked_up"})).status_code == 200
    seq = (await row(repo))["seq"]
    assert (await ack(client_for, app, h, {"kind": "decision.picked_up"})).status_code == 422
    assert await ev_count(repo) == 1 and (await row(repo))["seq"] == seq


async def test_write_read_and_access_tokens_without_ack_are_403(make_app, client_for):
    app, repo = await setup(make_app)
    for scopes in ("write", "read", "read,write", "read,write,human"):
        h = bearer(await add_token(repo, name=f"t-{scopes}", scopes=scopes))
        assert (await ack(client_for, app, h, {"kind": "decision.delivered"})).status_code == 403, scopes
    h = bearer(await add_token(repo, name="ing", scopes="ingest", source="kanban"))
    assert (await ack(client_for, app, h, {"kind": "decision.delivered"})).status_code == 403
    assert (await ack(client_for, app, {}, {"kind": "decision.delivered"})).status_code == 401
    assert await ev_count(repo) == 0


async def test_access_session_is_refused_even_though_it_holds_all_scopes(make_app, client_for):
    app, repo = await setup(make_app)
    owner = {"Cf-Access-Jwt-Assertion": sign(claims())}
    before = await row(repo)
    r = await ack(client_for, app, owner, {"kind": "decision.delivered"})
    assert r.status_code == 403
    assert await row(repo) == before and await ev_count(repo) == 0


async def test_delivered_is_an_event_with_no_status_change_and_is_idempotent(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    before = await row(repo)
    r1 = await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": "msg 1"})
    mid = await row(repo)
    r2 = await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": " msg 1 "})
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()
    assert await ev_count(repo) == 1
    (ev,) = await repo.query("select kind, payload from decision_events")
    assert (ev["kind"], json.loads(ev["payload"])) == ("decision.delivered", {"evidence": "msg 1"})
    after = await row(repo)
    assert after == mid and mid["seq"] == before["seq"] + 1
    assert (after["status"], after["status_at"], after["outcome_evidence"]) == (
        before["status"], before["status_at"], before["outcome_evidence"])
    # a different payload is a new event
    assert (await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": "msg 2"})).status_code == 200
    assert await ev_count(repo) == 2


async def test_ack_bumps_seq_so_the_mirror_feed_sees_it(make_app, client_for):
    app, repo = await setup(make_app)
    await mk_decision(repo, "D-2")
    rh = bearer(await add_token(repo, name="ro", scopes="read"))
    async with client_for(app) as c:
        cursor = (await c.get("/api/decisions?since=0", headers=rh)).json()["cursor"]
    h = await ack_h(repo)
    for kind, status in (("decision.delivered", "answered"), ("decision.picked_up", "picked_up")):
        assert (await ack(client_for, app, h, {"kind": kind})).status_code == 200
        async with client_for(app) as c:
            body = (await c.get(f"/api/decisions?since={cursor}", headers=rh)).json()
        assert [(d["reply_code"], d["status"]) for d in body["decisions"]] == [("D-1", status)]
        assert body["cursor"] == cursor + 1
        cursor = body["cursor"]


async def test_ack_never_touches_answer_fields(make_app, client_for):
    app, repo = await setup(make_app)
    h = await ack_h(repo)
    before = await row(repo)
    for body in ({"kind": "decision.delivered", "evidence": "d"}, {"kind": "decision.picked_up"},
                 {"kind": "decision.failed", "evidence": "f"}):
        assert (await ack(client_for, app, h, body)).status_code == 200
        now = await row(repo)
        for k in ("answer", "pick", "answered_by", "answered_at", "answered_via", "question", "options"):
            assert now[k] == before[k], (body, k)


async def test_view_shows_when_the_answer_was_first_delivered(make_app, client_for):
    """The decision view's `delivered_at`: the first decision.delivered event's time, null before one."""
    app, repo = await setup(make_app)
    owner = {"Cf-Access-Jwt-Assertion": sign(claims())}
    assert (await get_one(client_for, app, owner)).json()["delivered_at"] is None
    h = await ack_h(repo)
    clock = app.state.clock
    first = int(clock())
    app.state.clock = lambda: first
    assert (await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": "wake:s1"})).status_code == 200
    app.state.clock = lambda: first + 100
    assert (await ack(client_for, app, h, {"kind": "decision.delivered", "evidence": "turn:s2"})).status_code == 200
    app.state.clock = clock
    out = (await get_one(client_for, app, owner)).json()
    assert out["delivered_at"] == first  # the earliest delivery, not the latest


async def test_too_late_is_recorded_once_and_leaves_the_status(make_app, client_for):
    """The router's report that the answer came after the agent's ask had closed: recorded once per evidence, the
    status stays, and the view shows when (`too_late_at`); `delivered_at` stays null."""
    app, repo = await setup(make_app)
    owner = {"Cf-Access-Jwt-Assertion": sign(claims())}
    assert (await get_one(client_for, app, owner)).json()["too_late_at"] is None
    h = await ack_h(repo)
    before = await row(repo)
    body = {"kind": "decision.too_late", "evidence": "ask expired"}
    first = await ack(client_for, app, h, body)
    assert first.status_code == 200 and first.json()["status"] == "answered"
    assert (await ack(client_for, app, h, body)).status_code == 200
    assert await ev_count(repo) == 1
    after = await row(repo)
    assert (after["status"], after["outcome_evidence"]) == (before["status"], None)
    assert after["seq"] == before["seq"] + 1  # moved once, so a mirror sees the report
    out = (await get_one(client_for, app, owner)).json()
    assert out["too_late_at"] is not None and out["delivered_at"] is None
    assert [e["kind"] for e in out["events"]] == ["decision.too_late"]
    assert out["events"][0]["payload"] == {"evidence": "ask expired"}


async def test_too_late_needs_the_ack_token(make_app, client_for):
    app, repo = await setup(make_app)
    owner = {"Cf-Access-Jwt-Assertion": sign(claims())}
    r = await ack(client_for, app, owner, {"kind": "decision.too_late", "evidence": "ask expired"})
    assert r.status_code == 403 and await ev_count(repo) == 0
