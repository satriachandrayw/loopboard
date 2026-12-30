"""Plugins (docs/plugins.md): off by default, one key right each, the newest report only, and a bad one refused."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from loopboard.model import parse_ts
from loopboard.plugins import MAX_BYTES, PLUGINS, enabled
from loopboard.plugins.base import read
from tests.test_auth import access_app, add_token, bearer, claims, sign

EXAMPLE = json.loads((Path(__file__).parent / "data" / "plugin_sandboxes.json").read_text())
MADE = parse_ts(EXAMPLE["made_at"])
SEND, SHOW = "/api/ingest/plugins/sandboxes", "/api/plugins/sandboxes"


def report(**changes):
    return copy.deepcopy(EXAMPLE) | changes


class Board:
    def __init__(self, make_app, client_for, plugins="sandboxes"):
        self.now = MADE + 60
        self.app, self.repo = make_app(clock=lambda: self.now, plugins=plugins)
        self._client = client_for

    async def keys(self):
        self.key = await add_token(self.repo, name="box", scopes="plugin:sandboxes")
        self.reader = await add_token(self.repo, name="r", scopes="read")
        return self

    async def call(self, method, path, token=None, **kw):
        async with self._client(self.app) as c:
            return await c.request(method, path, headers=bearer(token) if token else {}, **kw)

    async def send(self, body, token=None):
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return await self.call("POST", SEND, token or self.key, content=content)

    async def show(self):
        r = await self.call("GET", SHOW, self.reader)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
async def b(make_app, client_for):
    return await Board(make_app, client_for).keys()


async def test_the_page_reads_the_report_that_was_sent(b):
    assert await b.show() == {"id": "sandboxes", "report": None}
    r = await b.send(report())
    assert (r.status_code, r.json()) == (200, {"stored": True})
    got = await b.show()
    assert got["report"] == EXAMPLE
    assert (got["made_at"], got["arrived_at"], got["old_after"], got["tasks"]) == (MADE, MADE + 60, 900, [])


async def test_one_row_and_an_older_report_is_ignored(b):
    await b.send(report())
    late = await b.send(report(made_at="2026-12-30T21:12:00+07:00", machines=[]))
    assert (late.status_code, late.json()) == (200, {"stored": False})
    assert (await b.show())["report"] == EXAMPLE
    assert (await b.send(report(made_at="2026-12-30T21:15:00+07:00", machines=[]))).json() == {"stored": True}
    assert (await b.show())["report"]["machines"] == []
    assert (await b.repo.first("select count(*) as n from plugin_reports"))["n"] == 1


def broken():
    def at(path, value):
        r = report()
        *way, last = path
        x = r
        for k in way:
            x = x[k]
        x[last] = value
        return r
    yield "not json", b"{"
    yield "not an object", b"[]"
    yield "nested without end", b"[" * 60_000
    yield "another shape", at(["shape"], 2)
    yield "no time zone", at(["made_at"], "2026-12-30T21:14:00")
    yield "a clock ahead", at(["made_at"], "2026-12-31T21:14:00+07:00")
    yield "an unknown part", at(["read", 0, "part"], "moon")
    yield "a part twice", at(["read", 0, "part"], "ci")
    yield "a script as address", at(["running", 1, "url"], "javascript:alert(1)")
    yield "a data address", at(["waiting", "ci", 0, "url"], "data:text/html,x")
    yield "a number as title", at(["waiting", "agents", 0, "title"], 5)
    yield "a title too long", at(["waiting", "agents", 0, "title"], "x" * 501)
    yield "an unknown level", at(["waiting", "agents", 0, "level"], "urgent")
    yield "too many rows", at(["machines"], [{"name": "m", "open": True, "parts": []}] * 201)
    yield "minutes that are no number", b'{"today":{"ci":{"started":1,"typical_minutes":NaN}}}'
    yield "started without its waits", at(["today", "ci"], {"made_at": EXAMPLE["made_at"], "started": 3})
    r = report()
    del r["waiting"]
    yield "no waiting list", r


@pytest.mark.parametrize("name,body", list(broken()), ids=lambda x: x if isinstance(x, str) else "")
async def test_a_broken_report_is_refused_and_the_last_good_one_stays(b, name, body):
    await b.send(report())
    r = await b.send(body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str), r.text
    assert (await b.show())["report"] == EXAMPLE


async def test_brackets_inside_a_text_are_only_text(b):
    r = report()
    r["machines"][0]["closed_why"] = 'a "quote" \\ ' + "[{" * 100
    assert (await b.send(r)).status_code == 200


async def test_a_report_that_is_too_large_is_refused(b):
    await b.send(report())
    r = await b.send(json.dumps(report()).encode() + b" " * MAX_BYTES)
    assert r.status_code == 413
    assert (await b.show())["report"] == EXAMPLE


async def test_what_the_script_may_leave_out(b):
    """A part never read has no last_good_at, today.ci can be missing, and nothing started means no minutes."""
    r = report(today={"agents": {"made_at": EXAMPLE["made_at"], "started": 0}})
    r["read"][1] = {"part": "ci", "ok": False}
    r["running"][0] = {"part": "agents", "machine": "machine-a", "state": "working", "since": EXAMPLE["made_at"]}
    assert (await b.send(r)).status_code == 200
    assert (await b.show())["report"] == r


async def test_a_field_nobody_knows_is_not_stored_and_broken_text_does_not_fail(b):
    r = report(address="10.0.0.1")
    r["machines"][0]["address"] = "10.0.0.1"
    r["machines"][0]["name"] = "half \ud83d"
    assert (await b.send(r)).status_code == 200
    row = await b.repo.first("select report from plugin_reports")
    assert "10.0.0.1" not in row["report"]
    assert (await b.show())["report"]["machines"][0]["name"] == "half \ufffd"


async def test_a_record_leads_to_its_task_and_one_without_a_match_does_not(b):
    writer = await add_token(b.repo, name="w", scopes="read,write")
    orca = await add_token(b.repo, name="o", scopes="ingest", source="orca")
    assert (await b.call("POST", "/api/projects", writer, json={"key": "SHOP", "name": "Shop"})).status_code < 300
    item = {"external_id": "builder#901", "title": "Shorter report", "status_category": "in_progress", "waiting_on": "agent:builder",
            "last_activity_at": EXAMPLE["made_at"], "project_key": "SHOP", "own_task": True}
    r = await b.call("POST", "/api/ingest", orca, json={"source": "orca", "items": [item, item | {"external_id": "editor#903", "own_task": False}]})
    assert r.status_code == 200, r.text
    await b.send(report())
    key = (await b.repo.first("select t.key from items i join tasks t on t.id = i.task_id where i.external_id = 'builder#901'"))["key"]
    # editor#903 is on the board without a task, the others are not on it.
    assert (await b.show())["tasks"] == [{"source": "orca", "id": "builder#901", "key": key}]


async def test_the_key_sends_this_report_and_nothing_else(b):
    for scopes, source in (("read", None), ("read,write,human", None), ("ingest", "orca"), ("plugin:other", None), ("plugin:sandboxes,read", None)):
        other = await add_token(b.repo, name=scopes, scopes=scopes, source=source)
        assert (await b.send(report(), other)).status_code == 403, scopes
    assert (await b.call("POST", SEND, content=b"{}")).status_code == 401
    for method, path in (("GET", SHOW), ("GET", "/api/board"), ("GET", "/api/health"), ("POST", "/api/ingest"), ("POST", "/api/projects")):
        assert (await b.call(method, path, b.key, json={} if method == "POST" else None)).status_code == 403, path
    assert (await b.show())["report"] is None


async def test_the_signed_in_owner_reads_the_page_but_sends_no_report(make_app, client_for):
    app, _ = access_app(make_app)
    app.state.plugins = "sandboxes"
    owner = {"Cf-Access-Jwt-Assertion": sign(claims())}
    async with client_for(app) as c:
        assert (await c.get(SHOW, headers=owner)).status_code == 200
        assert (await c.post(SEND, headers=owner, json=EXAMPLE)).status_code == 403


async def test_switched_off_there_is_no_plugin(make_app, client_for):
    for off in (None, "", "other", "sandbox"):
        b = await Board(make_app, client_for, plugins=off).keys()
        seen = []
        b.repo.db.prepare = lambda sql, real=b.repo.db.prepare: (seen.append(sql), real(sql))[1]
        assert (await b.send(report())).status_code == 404
        assert (await b.call("GET", SHOW, b.reader)).status_code == 404
        r = await b.call("GET", "/api/health", b.reader)
        assert r.json() == {"ok": True, "principal": "r", "answer_enabled": False, "obsidian_vault": "", "obsidian_prefix": ""}
        assert (await b.call("GET", "/api/board", b.reader)).status_code == 200
        assert seen and not any("plugin_reports" in s for s in seen)


async def test_health_names_the_plugins_that_are_on(b):
    assert (await b.call("GET", "/api/health", b.reader)).json()["plugins"] == ["sandboxes"]
    assert (await b.call("GET", "/api/plugins/other", b.reader)).status_code == 404


def test_the_setting_is_a_comma_list():
    assert enabled(" Sandboxes , other", PLUGINS) == ["sandboxes"]
    for off in (None, "", " , ", 5, "sandbox"):
        assert enabled(off, PLUGINS) == []


def _make(*scopes):
    script = Path(__file__).resolve().parents[1] / "scripts" / "make_token.py"
    return subprocess.run([sys.executable, str(script), "--name", "b", "--scopes", ",".join(scopes)], capture_output=True, text=True)


def test_make_token_makes_a_plugin_key_that_goes_alone():
    ok = _make("plugin:sandboxes")
    assert ok.returncode == 0 and "'plugin:sandboxes'" in ok.stdout, ok.stderr
    for bad in (("plugin:sandboxes", "read"), ("plugin:sandboxes", "human", "read"), ("plugin:other",)):
        assert _make(*bad).returncode != 0, bad


def test_the_example_in_the_docs_is_taken():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "plugins.md").read_text()
    body = doc.split("```json\n", 1)[1].split("```", 1)[0]
    made_at, kept = read(PLUGINS["sandboxes"], body.encode(), now=MADE)
    assert made_at == MADE and kept == json.loads(body)
