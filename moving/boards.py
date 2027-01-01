"""The real code of the board and the gateway on this computer, each with a database file of its own. Nothing leaves it.

The databases are sqlite through the stand-in for D1 that the tests use. It keeps two private boards: one for the old script,
one behind a private gateway for the new connector."""
import asyncio
import importlib.util
import json
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from contract_kit.standin import Server
from loopboard import gateway as board_end
from loopboard import source_answers
from loopboard.app import build_app
from loopboard.auth import new_token
from loopboard.db import Repo as BoardRepo
from loopboard_gateway.db import Repo as GatewayRepo
from loopboard_gateway.http import handle
from loopboard_gateway.pass_on import BoardDown, pass_on, tell
from loopboard_gateway.source import key_hash

import shown

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("board_fake_d1", ROOT / "worker" / "tests" / "fakes" / "d1.py")
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)


STARTED = 1  # the mark in a private board's file that it has the rows it starts with


def started(path: Path) -> bool:
    if not path.exists():
        return False
    with closing(sqlite3.connect(path)) as db:
        return db.execute("pragma application_id").fetchone()[0] == STARTED


def clock() -> int:
    return int(time.time() * 1000)


class D1(_fake.FakeD1):
    def __init__(self, path: Path, migrations: Path):
        self._conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("pragma synchronous = off")  # a private copy: speed counts, a power cut does not
        done = self._conn.execute("pragma user_version").fetchone()[0]
        for n, f in enumerate(sorted(migrations.glob("*.sql")), 1):
            if n > done:
                self._conn.executescript(f"begin; {f.read_text()}; pragma user_version = {n}; commit;")

    def rows(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self._conn.execute(sql, args)]


class Board:
    """The board: its web address for the old script, and the end the gateway calls."""

    def __init__(self, path: Path, source: str, projects: list[dict], seed: dict[str, list[dict]] | None = None):
        """`seed`: rows the board starts with, by table. All of them or none: `started` says whether it has them."""
        self.db, self.lock, self.source = D1(path, ROOT / "worker" / "migrations"), threading.Lock(), source
        for p in projects:
            self.db.rows("insert into projects(id, key, name, created_at) values (?, ?, ?, ?) on conflict do update set key = excluded.key, "
                         "name = excluded.name", p["id"], p["key"], p["name"], p["created_at"])
        if seed is not None and not started(path):
            self.db.rows("begin")  # one save for all: with one for each, tens of thousands of rows take longer than a comparison may
            for table, rows in seed.items():
                for r in rows:
                    self.db.rows(f"insert into {table}({', '.join(r)}) values ({', '.join('?' * len(r))})", *r.values())
            self.db.rows(f"pragma application_id = {STARTED}")
            self.db.rows("commit")
        self.key, hashed = new_token()
        self.db.rows("delete from api_tokens")
        self.db.rows("insert into api_tokens(name, token_hash, scopes, source, created_at) values ('compare', ?, 'ingest', ?, 0)", hashed, source)
        app = build_app(db=self.db)
        self.server = Server(lambda *a: self._alone(_asgi(app, *a)))

    def _alone(self, work):
        with self.lock:
            return asyncio.run(work)

    async def take_in(self, text: str) -> str:
        return json.dumps(await board_end.take_in(BoardRepo(self.db), json.loads(text), now=clock() // 1000))

    async def outcomes(self, text: str) -> str:
        return json.dumps(await source_answers.take_outcomes(BoardRepo(self.db), json.loads(text), now=clock() // 1000))

    async def probe(self) -> str:
        return await board_end.probe(BoardRepo(self.db), now=clock() // 1000)

    def shown(self) -> dict:
        return shown.read(self.db.rows(shown.sql(self.source)))


async def _asgi(app, method, path, headers, raw):
    said = {"body": b""}

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(m):
        if m["type"] == "http.response.start":
            said["status"] = m["status"]
        said["body"] += m.get("body", b"")
    path, _, query = path.partition("?")
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path, "raw_path": path.encode(), "scheme": "http",
               "query_string": query.encode(), "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()], "root_path": "",
               "client": ("127.0.0.1", 0), "server": ("127.0.0.1", 0)}, receive, send)
    return said["status"], json.loads(said["body"] or b"null")


class Gateway:
    """The gateway, with one source and its key. It passes on when asked (`settle`), which on Cloudflare happens by itself."""

    def __init__(self, path: Path, board: Board, declaration: dict):
        self.db, self.board, self.lock, self.source = D1(path, ROOT / "gateway" / "migrations"), board, threading.Lock(), board.source
        self.db.rows("insert into sources(source, label, every_minutes, commands, created_at) values (?, ?, ?, ?, ?) on conflict do nothing",
                     self.source, declaration["name"], declaration["every_minutes"], json.dumps(declaration["commands"]), clock())
        self.key, _ = new_token()
        self.db.rows("delete from keys")
        self.held: set[str] = set()
        self.db.rows("insert into keys(hash, source, name, created_at) values (?, ?, 'compare', ?)", key_hash(self.key), self.source, clock())
        self.server = Server(self._answer)

    def _answer(self, method, path, headers, raw):
        async def body():
            return raw
        with self.lock:
            status, said, more, _ = asyncio.run(handle(GatewayRepo(self.db), method, path, {k.lower(): v for k, v in headers.items()}, body, now=clock()))
        return status, said, more

    def settle(self) -> list[str]:
        """Pass everything on. Returns what is wrong: messages that still wait or are set aside. `held` then names the records
        a listing would close, but which the gateway keeps because they are too many at once."""
        with self.lock:
            try:
                asyncio.run(pass_on(GatewayRepo(self.db), self.board, self.source, clock=clock, seconds=60))
                asyncio.run(tell(GatewayRepo(self.db), self.board, self.source))
            except BoardDown as e:
                return [f"the private board stopped: {e}"]
        left = self.db.rows("select coalesce(substr(subject, 3), '') as record, state, reason from messages where state in ('waiting', 'aside')")
        self.held = {i for h in self.db.rows("select ids from holds") for i in json.loads(h["ids"])}
        return [f"{r['record']}: {r['state']}, {r['reason']}" for r in left]
