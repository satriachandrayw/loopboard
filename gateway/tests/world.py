"""The gateway and the board together, each on its own database, with ways to break them."""
import asyncio
import importlib.util
import json
import sqlite3
import time
from pathlib import Path

from kit_hooks import answer
from loopboard import gateway as board_end
from loopboard import source_answers
from loopboard.db import Repo as BoardRepo
from loopboard_gateway.db import Repo
from loopboard_gateway.http import handle
from loopboard_gateway.pass_on import BoardDown, every_minute, pass_on, tell

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("board_fake_d1", ROOT / "worker" / "tests" / "fakes" / "d1.py")
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)
MINUTE = 60_000
DAY = 24 * 60 * MINUTE


class D1(_fake.FakeD1):
    """D1's stand-in. Other work may run before each call, as on Cloudflare. `refuse(sql)` may raise."""

    def __init__(self, migrations: Path, path: str = ":memory:"):
        self._conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.refuse = None
        if not self._conn.execute("select 1 from sqlite_master").fetchone():
            for f in sorted(migrations.glob("*.sql")):
                self._conn.executescript(f.read_text())

    async def batch(self, stmts):
        await asyncio.sleep(0)
        if self.refuse:
            for s in stmts:
                self.refuse(s.sql)
        return await super().batch(stmts)

    def rows(self, sql, *args):
        return [dict(r) for r in self._conn.execute(sql, args)]


class Board:
    """The board's end as the gateway reaches it, with faults: `down`, `lose_answer`, `slow` (seconds), `break_on` (record id)."""

    def __init__(self, db: D1, clock):
        self.repo, self.clock = BoardRepo(db), clock
        self.down = self.lose_answer = False
        self.slow, self.break_on, self.fail_on = {}, None, None
        self.calls = []

    async def take_in(self, text: str) -> str:
        if self.down:
            raise ConnectionError("the board does not answer")
        body = json.loads(text)
        self.calls.append((body["source"], [m["id"] for m in body["messages"]]))
        await asyncio.sleep(self.slow.get(body["source"], 0))
        ids = [m.get("record", {}).get("id") for m in body["messages"]]
        if self.break_on in ids and self.break_on:
            raise RuntimeError("Worker exceeded CPU time limit")
        failing = [m for m in body["messages"] if self.fail_on and m.get("record", {}).get("id") == self.fail_on]
        got = await board_end.take_in(self.repo, {**body, "messages": [m for m in body["messages"] if m not in failing]}, now=self.clock() // 1000)
        got["results"] += [{"id": m["id"], "result": "failed", "reason": "a passing trouble"} for m in failing]
        if self.lose_answer:
            raise ConnectionError("the connection broke before the answer came")
        return json.dumps(got)

    async def outcomes(self, text: str) -> str:
        if self.down:
            raise ConnectionError("the board does not answer")
        got = await source_answers.take_outcomes(self.repo, json.loads(text), now=self.clock() // 1000)
        if self.lose_answer:
            raise ConnectionError("the connection broke before the answer came")
        return json.dumps(got)

    async def probe(self) -> str:
        if self.down:
            raise ConnectionError("the board does not answer")
        return await board_end.probe(self.repo, now=self.clock() // 1000)


class World:
    KEYS = {"kit-key": "desk", "kit-key-2": "desk", "kit-other-key": "shop"}

    def __init__(self, path: str = ":memory:", clock0: int | None = None):
        self.path, self.t0, self.skew = path, clock0, 0
        self.gdb = D1(ROOT / "gateway" / "migrations", path)
        self.bdb = D1(ROOT / "worker" / "migrations")
        self.board = Board(self.bdb, self.clock)
        for source in ("desk", "shop"):
            self.gdb._conn.execute("insert or ignore into sources(source, label, every_minutes, commands, can_look_up, created_at) "
                                   "values (?, ?, 5, '[\"note\",\"answer\",\"cancel\"]', 1, 0)", (source, source.title()))
        from loopboard_gateway.source import key_hash
        for key, source in self.KEYS.items():
            self.gdb._conn.execute("insert or ignore into keys(hash, source, name, created_at) values (?, ?, ?, 0)", (key_hash(key), source, key))
        self.n = 0

    def clock(self) -> int:
        return int(time.time() * 1000) + self.skew

    @property
    def repo(self) -> Repo:
        return Repo(self.gdb)

    def restart(self):
        """The gateway starts again with nothing but its database."""
        self.gdb._conn.close()
        self.gdb = D1(ROOT / "gateway" / "migrations", self.path)

    async def ask(self, method: str, path: str, body=None, key="kit-key", raw: bytes | None = None):
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else b""

        async def read():
            return data
        status, got, _, waits = await handle(self.repo, method, path, {"authorization": f"Bearer {key}", "content-length": str(len(data))},
                                             read, now=self.clock())
        return status, got, waits

    async def send(self, *messages, key="kit-key", on=True):
        """Send, and pass on as the Worker does after its answer. `on=False`: the gateway stops right after storing."""
        status, got, waits = await self.ask("POST", "/messages", {"messages": list(messages)}, key)
        assert status == 200, (status, got)
        if on and waits:
            try:
                await pass_on(self.repo, self.board, waits, clock=self.clock, seconds=5)
            except BoardDown:
                pass
        return got["results"]

    async def minute(self, ahead: int = MINUTE):
        self.skew += ahead
        return await every_minute(self.repo, self.board, clock=self.clock, seconds=5)

    def iso(self, ago_ms: int = 0) -> str:
        from datetime import UTC, datetime
        return datetime.fromtimestamp((self.clock() - ago_ms) / 1000, UTC).isoformat()

    def record(self, rid="T-1", version=1, *, title=None, state="todo", mid=None, **more):
        self.n += 1
        title = title or f"{rid} at {version}"
        return {"contract": 1, "id": mid or f"m{self.n}", "type": "record.changed",
                "record": {"id": rid, "version": version, "kind": "work", "title": title, "state": state,
                           "fingerprint": f"{title}/{state}"[:64], "waits_on": "agent:helper", **more}}

    def gone(self, rid="T-1", version=2):
        self.n += 1
        return {"contract": 1, "id": f"m{self.n}", "type": "record.gone", "record": {"id": rid, "version": version}}

    def listing(self, listed: dict, *, complete=True, started_ago=0, **more):
        self.n += 1
        return {"contract": 1, "id": f"m{self.n}", "type": "listing", "listing": {
            "started_at": self.iso(started_ago), "complete": complete, "records": [{"id": i, "fingerprint": f} for i, f in listed.items()], **more}}

    def report(self, **run):
        self.n += 1
        return {"contract": 1, "id": f"m{self.n}", "type": "run.report", "run": {"outcome": "good", **run}}

    # --- what is stored where ---
    def items(self, source="desk") -> dict[str, dict]:
        return {r["external_id"]: r for r in self.bdb.rows("select * from items where source = ?", source)}

    def events(self, rid: str) -> list[str]:
        return [e["kind"] for e in self.bdb.rows(
            "select e.kind from events e join items i on i.id = e.subject_id and e.subject_type = 'item' where i.external_id = ? order by e.id", rid)]

    def states(self, source="desk") -> dict[str, str]:
        return {r["id"]: r["state"] for r in self.gdb.rows("select id, state from messages where source = ?", source)}

    async def kit(self, method, path, headers, raw):
        """The same as kit_main.py, for the kit's own HTTP server."""
        if path.startswith("/kit/"):
            name = path.removeprefix("/kit/")
            if name == "clock":
                self.skew += json.loads(raw)["advance_seconds"] * 1000
                return 200, {}
            if name == "reset":
                self.skew = 0
            return await answer(self.repo, name, raw, self.clock())

        async def read():
            return raw
        status, body, more, waits = await handle(self.repo, method, path, {k.lower(): v for k, v in headers.items()}, read, now=self.clock())
        if waits:
            asyncio.get_running_loop().create_task(self._later(waits))
        return status, body, more

    async def _later(self, source):
        try:
            await pass_on(self.repo, self.board, source, clock=self.clock, seconds=5)
            await tell(self.repo, self.board, source)
        except BoardDown:
            pass
