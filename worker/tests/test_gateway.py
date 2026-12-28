"""The board's end of the gateway: each message used once, by itself, and nothing of today changed without it."""
import asyncio
import json

import httpx
import pytest

from loopboard import gateway
from tests.fakes.d1 import FakeD1

NOW = 1_770_000_000


def changed(seq, rid="T-1", *, mid=None, **more):
    return {"id": mid or f"m{seq}", "seq": seq, "at": NOW - 60, "type": "record.changed", "record": {
        "id": rid, "version": seq, "kind": "work", "title": f"{rid} at {seq}", "state": "todo", "fingerprint": "f",
        "waits_on": "agent:helper", **more}}


async def take(repo, *messages, source="desk", now=NOW):
    got = await gateway.take_in(repo, {"source": source, "messages": list(messages)}, now=now)
    return [r["result"] for r in got["results"]], [r.get("reason") for r in got["results"]]


async def one(repo, rid="T-1"):
    [r] = await repo.query("select * from items where external_id = ?", (rid,))
    return r


async def events(repo):
    return [e["kind"] for e in await repo.query("select kind from events order by id", ())]


async def test_used_once(repo):
    assert await take(repo, changed(1)) == (["applied"], [None])
    assert await take(repo, changed(1)) == (["already"], [None])
    assert await take(repo, changed(1), changed(1)) == (["already"] * 2, [None] * 2)
    assert (await events(repo)).count("item.created") == 1


async def test_an_older_one_changes_nothing(repo):
    await take(repo, changed(5))
    assert (await take(repo, changed(3)))[0] == ["already"]
    assert (await one(repo))["title"] == "T-1 at 5"


async def test_the_change_and_its_number_are_one_transaction(repo, monkeypatch):
    """The board stops while it writes: neither the change nor the number is there, so the next try does it all."""
    whole, broken = repo.batch, []

    async def batch(stmts):
        if any("gateway_records" in s[0] for s in stmts) and not broken:
            broken.append(1)
            return await whole([*stmts, ("insert into no_such_table values (1)", ())])
        return await whole(stmts)
    monkeypatch.setattr(repo, "batch", batch)
    [result], [reason] = await take(repo, changed(1))
    assert result == "failed" and "no_such_table" in reason
    assert await repo.query("select * from items", ()) == [] and await repo.query("select * from gateway_records", ()) == []
    assert (await take(repo, changed(1)))[0] == ["applied"]


async def test_a_newer_message_wins_whatever_its_own_time_says(repo):
    """The gateway knows the order. A source whose `last_activity_at` went back still gets its change on the board."""
    await take(repo, changed(1, last_activity_at="2026-02-01T00:00:00Z"))
    await take(repo, changed(2, last_activity_at="2026-01-01T00:00:00Z"))
    assert (await one(repo))["title"] == "T-1 at 2"


async def test_a_record_sent_once_per_ten_lines_keeps_every_line(repo):
    """What docs/contract.md asks for after a gap: oldest lines first, the newest line first in each message."""
    lines = [{"id": f"c{n:02}", "at": f"2026-01-01T00:00:{n // 2:02}Z", "by": "Helper", "kind": "comment", "text": f"Line {n}."}
             for n in range(24)]
    parts = [lines[0:10][::-1], lines[10:20][::-1], lines[14:24][::-1]]
    assert (await take(repo, *[{**changed(i + 1, progress=p), "id": f"m{i}"} for i, p in enumerate(parts)]))[0] == ["applied"] * 3
    assert [r["ref"] for r in await repo.query("select ref from progress order by at, id", ())] == [ln["id"] for ln in lines]


async def test_a_field_left_out_is_cleared_and_an_unread_one_is_kept(repo):
    await take(repo, changed(1, owner="agent:a", next_step="Write it", blocked_reason="other"))
    await take(repo, changed(2, not_read=["owner"]))
    r = await one(repo)
    assert (r["owner"], r["next_step"], r["blocked_reason"]) == ("agent:a", None, None)


async def test_an_unknown_project_never_stops_a_record(repo):
    assert (await take(repo, changed(1, project="NOPE", epic="NOPE-E1", task="NOPE-1")))[0] == ["applied"]


async def test_one_bad_message_among_good_ones(repo):
    results, reasons = await take(repo, changed(1, "A"), changed(2, "B", kind="context", project="NOPE", context={"summary": "x"}), changed(3, "C"))
    assert results == ["applied", "refused", "applied"] and "NOPE" in reasons[1]


async def test_gone_and_back(repo):
    await take(repo, changed(1))
    assert (await take(repo, {"id": "g", "seq": 2, "at": NOW, "type": "record.gone", "record": {"id": "T-1", "version": 2}}))[0] == ["applied"]
    assert (await one(repo))["status_category"] == "canceled"
    [e] = await repo.query("select payload from events where kind = 'item.updated'", ())
    assert json.loads(e["payload"])["gone_from_source"] is True
    await take(repo, changed(3))
    assert (await one(repo))["status_category"] == "todo"


async def test_a_listing_closes_only_what_no_newer_message_changed(repo):
    await take(repo, changed(1, "A"), changed(2, "B"), changed(5, "C"))
    close = {"id": "l", "seq": 4, "at": NOW, "type": "listing", "close": ["A", "B", "C", "never"]}
    assert (await take(repo, close))[0] == ["applied"]
    assert [(await one(repo, i))["status_category"] for i in "ABC"] == ["canceled", "canceled", "todo"]
    n = len(await events(repo))
    await take(repo, close)
    assert len(await events(repo)) == n


async def test_a_finished_record_stays_finished_when_it_is_gone(repo):
    await take(repo, changed(1, state="done"))
    await take(repo, {"id": "g", "seq": 2, "at": NOW, "type": "record.gone", "record": {"id": "T-1", "version": 2}})
    assert (await one(repo))["status_category"] == "done"


async def test_two_sources_with_the_same_ids(repo):
    await take(repo, changed(9))
    assert (await take(repo, changed(1), source="shop"))[0] == ["applied"]


async def test_the_report_makes_the_source_known_and_healthy(repo):
    from loopboard import source_runs
    await take(repo, {"id": "r", "seq": 1, "at": NOW, "type": "run.report", "run": {"outcome": "good", "every_minutes": 5, "started_at": "2026-02-02T02:39:00Z"}})
    [r] = await repo.query("select * from source_runs", ())
    assert r["source"] == "desk" and r["via_gateway"] == 1
    assert source_runs.state(r, now=NOW, connected=True) == "good"


@pytest.mark.parametrize("first", [None, "2026-02-01T00:00:00Z"])
async def test_two_calls_on_one_record_at_the_same_moment(repo, monkeypatch, first):
    """The older one is written after the newer one read the record. The newer one must still win."""
    if first:
        await take(repo, changed(1, last_activity_at=first))
    whole, raced = repo.batch, []

    async def batch(stmts):
        if not raced and any("gateway_records" in s[0] for s in stmts):
            raced.append(1)
            assert (await take(repo, changed(2, last_activity_at="2026-02-02T00:00:00Z")))[0] == ["applied"]
        return await whole(stmts)
    monkeypatch.setattr(repo, "batch", batch)
    assert (await take(repo, changed(3, last_activity_at="2026-02-01T12:00:00Z")))[0] == ["applied"]
    assert (await one(repo))["title"] == "T-1 at 3"


async def test_a_write_the_old_way_at_the_same_moment_does_not_swallow_the_change(repo, monkeypatch):
    from loopboard.ingest import ingest_items
    from loopboard.model import ItemIn
    await take(repo, changed(1))
    whole, raced = repo.batch, []

    async def batch(stmts):
        if not raced and any("gateway_records" in s[0] for s in stmts):
            raced.append(1)
            old = ItemIn(external_id="T-1", title="the old way", status_category="todo", waiting_on="agent:x", last_activity_at="2026-02-02T02:39:30Z")
            await ingest_items(repo, source="desk", items=[old], actor="t", via="t", now=NOW)
        return await whole(stmts)
    monkeypatch.setattr(repo, "batch", batch)
    assert (await take(repo, changed(2)))[0] == ["applied"]
    assert (await one(repo))["title"] == "T-1 at 2"


async def test_gone_while_an_older_change_is_written(repo, monkeypatch):
    whole, raced = repo.batch, []

    async def batch(stmts):
        if not raced and any("gateway_records" in s[0] for s in stmts):
            raced.append(1)
            await take(repo, changed(1))
        return await whole(stmts)
    monkeypatch.setattr(repo, "batch", batch)
    await take(repo, {"id": "l", "seq": 2, "at": NOW, "type": "listing", "close": ["T-1"]})
    assert (await one(repo))["status_category"] == "canceled"


async def test_probe(repo):
    assert await gateway.probe(repo, now=NOW) == "ok"
    assert await gateway.probe(repo, now=NOW + 1) == "ok"
    assert await gateway.probe(repo, now=NOW - 5) == "ok"


# --- an older run report, on today's address too ---

def report(started=None, **more):
    return {"outcome": "good", **({"started_at": started} if started else {}), **more}


@pytest.mark.parametrize(("first", "second", "kept"), [
    ("2026-02-02T02:00:00Z", "2026-02-02T01:00:00Z", 1), ("2026-02-02T01:00:00Z", "2026-02-02T02:00:00Z", 2),
    (None, "2026-02-02T01:00:00Z", 2), ("2026-02-02T01:00:00Z", None, 2), ("2026-02-03T01:00:00Z", "2026-02-02T01:00:00Z", 2)])
async def test_an_older_report_never_replaces_a_newer(repo, first, second, kept):
    from loopboard import source_runs
    await source_runs.store(repo, source="desk", run=source_runs.Run(**report(first, records=1)), now=NOW)
    await source_runs.store(repo, source="desk", run=source_runs.Run(**report(second, records=2)), now=NOW + 1)
    [r] = await repo.query("select records, via_gateway from source_runs", ())
    assert (r["records"], r["via_gateway"]) == (kept, 0)


# --- the Sources page's address ---

class FakeGateway:
    def __init__(self):
        self.asked = []

    async def overview(self):
        return json.dumps({"status": 200, "body": {"sources": [{"name": "desk"}]}})

    async def try_again(self, *a):
        self.asked.append(a)
        return json.dumps({"status": 200, "body": {"state": "used", "reason": None}})

    async def dismiss(self, *a):
        self.asked.append(a)
        return json.dumps({"status": 200, "body": {"state": "dismissed"}})

    async def held(self, *a):
        self.asked.append(a)
        return json.dumps({"status": 409, "body": {"error": "changed", "detail": "look again"}})


@pytest.fixture
async def client(make_app, monkeypatch):
    from tests.test_auth import add_token

    async def _client(gateway=None, scopes="read,write"):
        app, repo = make_app(gateway=gateway)
        token = await add_token(repo, scopes=scopes)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers={"Authorization": f"Bearer {token}"})
    return _client


async def test_no_gateway(client):
    c = await client()
    assert (await c.get("/api/ingest/gateway")).json() == {"connected": False, "sources": []}
    assert (await c.post("/api/ingest/gateway/desk/retry", json={"id": "m"})).status_code == 404


async def test_with_a_gateway(client):
    g = FakeGateway()
    c = await client(g)
    assert (await c.get("/api/ingest/gateway")).json() == {"connected": True, "answers": True, "sources": [{"name": "desk"}]}
    assert (await c.post("/api/ingest/gateway/desk/retry", json={"id": "m"})).json()["state"] == "used"
    r = await c.post("/api/ingest/gateway/desk/held", json={"code": "c", "action": "close"})
    assert (r.status_code, r.json()["detail"]) == (409, "look again")
    assert (await c.post("/api/ingest/gateway/desk/held", json={"code": "c", "action": "all"})).status_code == 422
    assert [a[:3] for a in g.asked] == [("desk", "m", g.asked[0][2]), ("desk", "c", "close")]


async def test_dismiss(client):
    g = FakeGateway()
    c = await client(g)
    assert (await c.post("/api/ingest/gateway/desk/dismiss", json={"id": "m"})).json() == {"state": "dismissed"}
    assert g.asked[0][:2] == ("desk", "m")
    assert (await (await client(FakeGateway(), scopes="ingest")).post("/api/ingest/gateway/desk/dismiss", json={"id": "m"})).status_code == 403


# --- switched off at the gateway: every screen reads /api/sources ---

class Switch:
    def __init__(self, on=True):
        self.on, self.answers, self.asked = on, True, 0

    async def switches(self):
        self.asked += 1
        if self.answers == "never":
            await asyncio.sleep(60)
        if not self.answers:
            raise RuntimeError("gone")
        return json.dumps({"status": 200, "body": {"sources": {"desk": self.on}}})


@pytest.fixture
def board(make_app, client_for):
    """One source `desk` that reported `ago` seconds before now, through the gateway or the old way."""
    from tests.test_auth import add_token, bearer

    async def _board(switch, *, through=True, ago=100_000):
        app, repo = make_app(gateway=switch, clock=lambda: NOW)
        from loopboard import source_runs
        await source_runs.store(repo, source="desk", run=source_runs.Run(outcome="good", every_minutes=5), now=NOW - ago,
                                newest_with=gateway._used("desk", "", {"seq": 1, "id": "r"}, -1) if through else None)
        token = await add_token(repo, scopes="read")

        async def state():
            async with client_for(app) as c:
                r = await c.get("/api/sources", headers=bearer(token))
            assert r.status_code == 200
            return {s["name"]: s["state"] for s in r.json()["sources"]}["desk"]
        return state, repo
    return _board


async def test_switched_off_at_the_gateway_is_off_and_never_quiet(board):
    g = Switch()
    state, _ = await board(g)
    assert await state() == "quiet"
    g.on = False
    assert await state() == "off"
    g.on = True
    assert await state() == "quiet", "switched on again, and still nothing came"


@pytest.mark.parametrize("answers", [False, "never"])
async def test_without_an_answer_the_board_goes_on_with_what_it_last_knew(board, monkeypatch, answers):
    from loopboard.routes import gateway as routes
    monkeypatch.setattr(routes, "SWITCH_SECONDS", 0.05)
    g = Switch(on=False)
    state, _ = await board(g)
    assert await state() == "off"
    g.answers = answers
    assert await state() == "off"
    g.answers, g.on = True, True
    assert await state() == "quiet"
    g.answers = answers
    assert await state() == "quiet"


async def test_it_still_answers_when_it_cannot_note_the_switch(board, monkeypatch):
    state, repo = await board(Switch(on=False))

    async def refuse(self, stmts):
        raise RuntimeError("D1 is overloaded")
    monkeypatch.setattr(type(repo), "batch", refuse)
    assert await state() == "off"


async def test_a_source_that_went_back_to_the_old_way_does_not_follow_the_gateways_switch(board):
    g = Switch(on=False)
    state, repo = await board(g, through=False)
    from tests.test_auth import add_token
    await add_token(repo, name="desk-sync", scopes="ingest", source="desk")
    assert await state() == "quiet" and g.asked == 0, "and with no source on the gateway it is not even asked"


async def test_a_reader_may_look_but_not_decide(client):
    c = await client(FakeGateway(), scopes="read")
    assert (await c.get("/api/ingest/gateway")).status_code == 200
    assert (await c.post("/api/ingest/gateway/desk/retry", json={"id": "m"})).status_code == 403


async def test_a_gateway_that_does_not_answer(client):
    class Down:
        async def overview(self):
            raise RuntimeError("gone")
    c = await client(Down())
    r = await c.get("/api/ingest/gateway")
    assert r.status_code == 200 and r.json() == {"connected": True, "answers": False, "sources": []}


def test_migration_0033_only_adds():
    db = FakeD1()
    db.apply_migrations(upto="0032_source_runs.sql")
    db._conn.execute("insert into source_runs(source, first_heard_at, last_heard_at, outcome) values ('desk', 1, 1, 'good')")
    before = {r[0]: r[1] for r in db._conn.execute("select name, sql from sqlite_master where name != 'source_runs'")}
    db.apply_migrations(upto="0033_gateway.sql")
    after = {r[0]: r[1] for r in db._conn.execute("select name, sql from sqlite_master")}
    assert before.items() <= after.items()
    # The code that is live while the migration runs names its columns, so it goes on working.
    db._conn.execute("insert into source_runs(source, first_heard_at, last_heard_at, outcome) values ('shop', 1, 1, 'good')")
    assert db._conn.execute("select started_at, via_gateway from source_runs").fetchall()[0]["via_gateway"] == 0
