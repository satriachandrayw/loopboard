"""A source that stops says so on the board (docs/contract.md, `run.report`): last heard and last good run per source,
quiet worked out when the page is read, and nothing quiet before a first report."""
import pytest

from tests.test_auth import add_token, bearer

NOW = 1_800_000_000
MIN = 60


class Board:
    def __init__(self, make_app, client_for):
        self.now = NOW
        self.app, self.repo = make_app(clock=lambda: self.now)
        self._client = client_for
        self.keys = {}

    async def key(self, source, **kw):
        self.keys[source] = await add_token(self.repo, name=f"{source}-sync", scopes="ingest", source=source, **kw)

    async def call(self, method, path, token, body=None):
        async with self._client(self.app) as c:
            return await c.request(method, path, headers=bearer(token), json=body)

    async def report(self, source, outcome="good", *, expect=200, **run):
        r = await self.call("POST", "/api/ingest/messages", self.keys[source],
                            {"contract": 1, "id": "m1", "type": "run.report", "run": {"outcome": outcome, **run}})
        assert r.status_code == expect, r.text

    async def sources(self):
        if "read" not in self.keys:
            self.keys["read"] = await add_token(self.repo, name="r", scopes="read")
        r = await self.call("GET", "/api/sources", self.keys["read"])
        assert r.status_code == 200
        return {s["name"]: s for s in r.json()["sources"]}

    async def states(self):
        return {k: v["state"] for k, v in (await self.sources()).items()}


@pytest.fixture
def b(make_app, client_for):
    return Board(make_app, client_for)


async def test_stopping_one_source_turns_only_it_quiet_at_its_own_limit(b):
    every = {"orca": 5, "asks": 1, "kanban": 5, "github": 15, "wiki": 15}
    for s, n in every.items():
        await b.key(s)
        await b.report(s, records=3, every_minutes=n)
    for stopped, limit in (("orca", 15), ("github", 45), ("asks", 15)):
        start = b.now
        for minute in range(1, limit + 1):
            b.now = start + minute * MIN
            for s, n in every.items():
                if s != stopped and minute % n == 0:
                    await b.report(s, records=3, every_minutes=n)
            if minute == limit - 1:
                b.now = start + limit * MIN - 1
                assert set((await b.states()).values()) == {"good"}, stopped
                b.now = start + limit * MIN
        assert await b.states() == {s: "quiet" if s == stopped else "good" for s in every}
        await b.report(stopped, every_minutes=every[stopped])  # one good run clears it
        assert (await b.states())[stopped] == "good"


async def test_a_run_that_fails_every_time_is_heard_but_not_good(b):
    await b.key("orca")
    await b.report("orca", records=700, every_minutes=5)
    for n in range(1, 4):
        b.now = NOW + n * 5 * MIN
        await b.report("orca", "failed", reason="orca exited 1", every_minutes=5)
    s = (await b.sources())["orca"]
    assert (s["state"], s["last_heard_at"], s["last_good_at"]) == ("quiet", NOW + 900, NOW)
    assert (s["last_run"], s["reason"], s["records"]) == ("failed", "orca exited 1", 700)


async def test_a_source_that_never_had_a_good_run_turns_quiet_from_its_first_report(b):
    await b.key("orca")
    await b.report("orca", "failed", reason="x", every_minutes=5)
    assert (await b.states())["orca"] == "good"
    b.now += 15 * MIN
    s = (await b.sources())["orca"]
    assert s["state"] == "quiet" and s["last_good_at"] is None


async def test_partly_good_counts_as_a_good_run_and_lists_what_was_skipped(b):
    await b.key("orca")
    skipped = [{"id": "worker ctx_1", "reason": "Orca no longer has this worker"}]
    await b.report("orca", "partly_good", records=9, skipped=skipped, skipped_total=1, every_minutes=5)
    s = (await b.sources())["orca"]
    assert (s["state"], s["skipped"], s["skipped_total"]) == ("partly_good", skipped, 1)
    # nothing changed since, so nothing was read again: still skipped
    b.now += MIN
    await b.report("orca", unchanged=True)
    s = (await b.sources())["orca"]
    assert (s["state"], s["skipped_total"], s["records"], s["last_good_at"]) == ("partly_good", 1, 9, b.now)
    await b.report("orca", records=10)
    s = (await b.sources())["orca"]
    assert (s["state"], s["skipped"], s["skipped_total"]) == ("good", [], 0)


async def test_an_unchanged_run_after_a_failed_one_is_good(b):
    await b.key("asks")
    await b.report("asks", "failed", reason="x")
    await b.report("asks", unchanged=True)
    s = (await b.sources())["asks"]
    assert (s["state"], s["last_run"], s["reason"]) == ("good", "good", None)


async def test_a_source_switched_off_never_turns_quiet(b):
    await b.key("paperclip")
    await b.report("paperclip", every_minutes=15)
    await b.report("paperclip", "off")
    b.now += 30 * 86400
    assert (await b.states())["paperclip"] == "off"


async def test_a_source_whose_key_was_revoked_is_switched_off(b):
    await b.key("old")
    await b.report("old")
    await b.repo.execute("update api_tokens set revoked_at = 5 where source = 'old'")
    b.now += 86400
    assert (await b.states())["old"] == "off"
    await b.key("new-key-first-revoked", revoked=5)
    assert "new-key-first-revoked" not in await b.states()


async def test_before_any_report_no_source_is_quiet(b):
    await b.key("orca")
    await add_token(b.repo, name="runner", scopes="runner:hermes")
    b.now += 365 * 86400
    assert await b.states() == {"orca": "unknown"}


async def test_the_source_comes_from_the_key(b):
    await b.key("orca")
    await b.key("kanban")
    r = await b.call("POST", "/api/ingest/messages", b.keys["orca"], {
        "contract": 1, "id": "m", "type": "run.report", "source": "kanban", "run": {"outcome": "good"}})
    assert r.status_code == 200
    assert await b.states() == {"orca": "good", "kanban": "unknown"}
    unbound = await add_token(b.repo, name="u", scopes="ingest")
    read = await add_token(b.repo, name="rr", scopes="read", source="orca")
    msg = {"contract": 1, "id": "m", "type": "run.report", "run": {"outcome": "good"}}
    assert (await b.call("POST", "/api/ingest/messages", unbound, msg)).status_code == 403
    assert (await b.call("POST", "/api/ingest/messages", read, msg)).status_code == 403


async def test_an_unknown_field_is_ignored_and_a_wrong_message_refused(b):
    await b.key("orca")
    ok = {"contract": 1, "id": "m", "type": "run.report", "later": 1, "run": {"outcome": "good", "later": {"x": 1}}}
    assert (await b.call("POST", "/api/ingest/messages", b.keys["orca"], ok)).status_code == 200
    for bad in ({"contract": 2}, {"type": "record.changed"}, {"run": {"outcome": "fine"}}, {"id": ""},
                {"run": {"outcome": "partly_good"}}, {"run": {"outcome": "good", "every_minutes": 0}}):
        assert (await b.call("POST", "/api/ingest/messages", b.keys["orca"], {**ok, **bad})).status_code == 422, bad


async def test_a_secret_in_a_reason_is_never_stored(b):
    await b.key("orca")
    secret = "lb_" + "a" * 32
    await b.report("orca", "partly_good", skipped=[{"id": "1", "reason": f"token {secret}"}])
    assert secret not in str(await b.repo.query("select * from source_runs"))


async def test_a_report_writes_one_row_and_no_event(b):
    await b.key("orca")
    before = await b.repo.first("select count(*) n from events")
    for _ in range(5):
        await b.report("orca")
    assert await b.repo.first("select count(*) n from events") == before
    assert await b.repo.first("select count(*) n from source_runs") == {"n": 1}
