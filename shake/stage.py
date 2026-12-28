"""The board under test, on this computer only. Everything a case sends goes through `Stage.send`, the one place that has
to change when a source moves to the gateway.

`InProcess` is the Worker's own code on a database in memory: thousands of cases an hour. `LocalWorker` is a real local
Worker with a database file of its own, one at a time: what fails in process has to fail there too before it counts."""
import asyncio
import importlib.util
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(os.environ.get("SHAKE_ROOT") or Path(__file__).resolve().parents[1])  # the copy under test (selfproof.py)
sys.path[:0] = [str(ROOT / "worker" / "src"), str(ROOT / "connectors" / "src")]

PORT = 8796
BASE = f"http://localhost:{PORT}"
START = 1_796_000_000  # the case's clock at its first step
# The local Worker runs from a copy whose entry file takes the time from the test (a header); nothing else differs.
ENTRY = """NOW, DOWN = [0], [False]
reader.SURE.update(ALL_SURE)


async def _second(body):
    if DOWN[0]:
        raise TimeoutError
    return second_reader(body)


_board = build_app(clock=lambda: NOW[0], reader=("auto", _second))


async def app(scope, receive, send):
    for k, v in scope.get("headers") or ():
        if bytes(k).lower() == b"x-shake-now":
            NOW[0] = int(bytes(v))
        if bytes(k).lower() == b"x-shake-second":
            DOWN[0] = bytes(v) == b"down"
    await _board(scope, receive, send)
"""
# The filing reader's two models, played by one rule: they name the same one of what is offered, right or wrong. The board has to
# end well whatever they say. The local Worker gets this text too, so it stands on its own.
SECOND = '''
def one_of(options, text):
    import zlib
    options = sorted(options)
    return options[zlib.crc32(text.encode("utf-8", "replace")) % len(options)] if options else None


def second_reader(body):
    return {"result": {"answers": {q: {"choice": one_of([k for k in v["criteria"] if k != "none"], body["state"])}
                                   for q, v in body["questions"].items()}}}
'''
exec(SECOND)
# More than it files by itself today: whatever it may file one day has to end well too.
ALL_SURE = {"epic": 70, "task": 70, "change": 70}
AGENTS = {"builder": "hermes", "carrier": "paperclip"}
TOKENS = {"ui": ("read,write,human", None), "reader": ("read,write", None), "orca": ("ingest", "orca"), "github": ("ingest", "github"),
          "github-issues": ("ingest", "github-issues"), "kanban": ("ingest", "kanban"), "paperclip": ("ingest", "paperclip"),
          "run-orca": ("runner:orca", None), "run-hermes": ("runner:hermes", None), "run-paperclip": ("runner:paperclip", None)}


class NotLocal(SystemExit):
    pass


def only_local(url: str) -> str:
    """The test talks to its own Worker and to nothing else."""
    u = urlsplit(url)
    if u.scheme != "http" or u.hostname not in ("localhost", "127.0.0.1") or u.port != PORT or u.username:
        raise NotLocal(f"refused: {url!r} is not the test's own Worker at {BASE}")
    return url


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stage:
    """`now` is the case's clock (epoch seconds)."""

    def __init__(self):
        from loopboard.auth import new_token
        self.now, self.keys = START, {who: new_token() for who in TOKENS}
        self.second_down = False  # the filing reader's second model does not answer

    def send(self, method: str, url: str, body, who: str) -> tuple[int, object]:
        """(status, JSON). `body` is bytes or something to send as JSON."""
        only_local(url)
        raw = body if isinstance(body, bytes | None) else json.dumps(body).encode()
        return self._send(method, url[len(BASE):], raw, self.keys[who][0])

    def call(self, method: str, path: str, body=None, who="ui"):
        status, out = self.send(method, BASE + path, body, who)
        if status >= 400:
            raise RuntimeError(f"{method} {path}: {status} {out}")
        return out

    def _seed(self, db: sqlite3.Connection) -> None:
        for who, (scopes, source) in TOKENS.items():
            db.execute("insert into api_tokens(name, token_hash, scopes, source, created_at) values (?, ?, ?, ?, 0)",
                       (who, self.keys[who][1], scopes, source))

    def close(self) -> None:
        pass


class InProcess(Stage):
    name = "in process"

    def __init__(self):
        super().__init__()
        from loopboard import reader
        from loopboard.app import build_app
        from loopboard.db import Repo
        reader.SURE.update(ALL_SURE)
        fake = _module("shake_fake_d1", ROOT / "worker" / "tests" / "fakes" / "d1.py")
        self.db = fake.FakeD1()
        self.db.apply_migrations()
        self._seed(self.db._conn)
        self.clean = sqlite3.connect(":memory:")
        self.db._conn.backup(self.clean)
        self.repo, self.loop = Repo(self.db), asyncio.new_event_loop()
        self.app = build_app(db=self.db, clock=lambda: self.now, nudge_enabled=True, bump_agents=AGENTS, answer_enabled=True,
                             paperclip_notes="DEMO", paperclip_answers="DEMO", reader=("auto", self._second))

    async def _second(self, body):
        if self.second_down:
            raise TimeoutError
        return second_reader(body)  # noqa: F821 - in SECOND

    def reset(self) -> None:
        self.now = START
        self.clean.backup(self.db._conn)

    def advance(self, seconds: int) -> None:
        self.now += seconds

    def rows(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.db._conn.execute(sql, args)]

    def cron(self) -> None:
        from loopboard import autofile, card_answers, cron, record_links, task_fill

        async def run():  # the passes of main.py's `scheduled` that file work or fill a task
            await cron.run_stall_transitions(self.repo, now=self.now)
            await card_answers.expire(self.repo, now=self.now)
            await record_links.settle(self.repo, actor="cron", via="cron", now=self.now)
            await task_fill.run(self.repo, actor="cron", via="cron", now=self.now)
            await autofile.run(self.repo, now=self.now, mode="auto")
        self.loop.run_until_complete(run())

    def _send(self, method, path, raw, key):
        said = {"body": b"", "status": 0}

        async def receive():
            return {"type": "http.request", "body": raw or b"", "more_body": False}

        async def send(m):
            if m["type"] == "http.response.start":
                said["status"] = m["status"]
            said["body"] += m.get("body", b"")
        path, _, query = path.partition("?")
        try:
            self.loop.run_until_complete(self.app({
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path, "root_path": "",
                "raw_path": path.encode(), "scheme": "http", "query_string": query.encode(), "client": ("127.0.0.1", 0),
                "server": ("localhost", PORT), "headers": [(b"host", f"localhost:{PORT}".encode()), (b"authorization", f"Bearer {key}".encode()),
                                                           (b"content-type", b"application/json")]}, receive, send))
        except Exception as e:  # noqa: BLE001 - what a real Worker answers with a 500
            return 500, f"{type(e).__name__}: {e}"
        return said["status"], json.loads(said["body"] or b"null")

    def close(self):
        self.loop.close()


class LocalWorker(Stage):
    name = "local Worker"

    def __init__(self):
        super().__init__()
        import socket
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", PORT)) == 0:
                raise SystemExit(f"port {PORT} is taken: another run's Worker? Only one runs at a time")
        self.dir, self.dev = Path(tempfile.mkdtemp(prefix="lb-shake-")), None
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLOUDFLARE_")} | {"WRANGLER_SEND_METRICS": "false"}
        here = self.dir / "worker"
        try:
            shutil.copytree(ROOT / "worker", here, ignore=shutil.ignore_patterns(".venv", ".wrangler", "tests", "public", "__pycache__", "*.local.jsonc", ".dev.vars"))
            (here / "public").mkdir()
            entry = (here / "src" / "main.py").read_text()
            if entry.count("app = build_app()\n") != 1:
                raise SystemExit("the Worker's entry file has changed: see ENTRY in shake/stage.py")
            (here / "src" / "main.py").write_text(entry.replace("app = build_app()\n", SECOND + f"\n\nfrom loopboard import reader  # noqa: E402\nALL_SURE = {ALL_SURE}\n" + ENTRY).replace("time.time()", "NOW[0]"))
            r = subprocess.run(["npx", "--yes", "wrangler", "d1", "migrations", "apply", "loopboard", "--local", "--persist-to", str(self.dir / "d1")],
                               cwd=here, env=env, capture_output=True, text=True, timeout=600)
            if r.returncode:
                raise SystemExit(f"the local database was not made:\n{r.stdout[-1500:]}{r.stderr[-1500:]}")
            [self.file] = [p for p in self.dir.rglob("miniflare-D1DatabaseObject/*.sqlite") if p.name != "metadata.sqlite"]
            self.db = sqlite3.connect(self.file, isolation_level=None, timeout=30)
            self.db.row_factory = sqlite3.Row
            self._seed(self.db)
            # What a fresh database holds, to go back to between cases without a new start.
            self.tables = [r[0] for r in self.db.execute("select name from sqlite_master where type = 'table' and sql not like '%virtual%' "
                                                         "and name not like 'sqlite_%' and name not like '\\_cf%' escape '\\'")]
            self.triggers = [tuple(r) for r in self.db.execute("select name, sql from sqlite_master where type = 'trigger'")]
            self.first = {t: [tuple(r) for r in self.db.execute(f"select * from {t}")] for t in self.tables}
            var = {"NUDGE_ENABLED": "true", "BUMP_AGENTS": json.dumps(AGENTS), "DECISIONS_ANSWER_ENABLED": "true", "AUTO_FILING": "auto",
                   "PAPERCLIP_NOTES": "DEMO", "PAPERCLIP_ANSWERS": "DEMO"}
            self.log = open(self.dir / "dev.log", "w")
            self.dev = subprocess.Popen(["uv", "run", "-q", "--python", "3.13", "pywrangler", "dev", "--port", str(PORT),
                                         "--persist-to", str(self.dir / "d1"), *(x for k, v in var.items() for x in ("--var", f"{k}:{v}"))],
                                        cwd=here, env={k: v for k, v in env.items() if k != "VIRTUAL_ENV"}, stdout=self.log,
                                        stderr=subprocess.STDOUT, start_new_session=True)
            for _ in range(150):
                if self.dev.poll() is not None:
                    break
                if self.send("GET", BASE + "/api/health", None, "ui")[0] == 200:
                    return
                time.sleep(2)
            raise SystemExit(f"the Worker did not start:\n{(self.dir / 'dev.log').read_text()[-1500:]}")
        except BaseException:
            self.close()
            raise

    def reset(self):
        self.now = START
        self.db.execute("pragma foreign_keys = off")
        self.db.execute("begin immediate")
        for name, _ in self.triggers:  # the history can't be deleted otherwise; they come back in this transaction
            self.db.execute(f"drop trigger {name}")
        for t in self.tables:
            self.db.execute(f"delete from {t}")
            for r in self.first[t]:
                self.db.execute(f"insert into {t} values ({', '.join('?' * len(r))})", r)
        self.db.execute("delete from sqlite_sequence")
        for _, sql in self.triggers:
            self.db.execute(sql)
        self.db.execute("commit")

    def advance(self, seconds):
        self.now += seconds

    def rows(self, sql, *args):
        return [dict(r) for r in self.db.execute(sql, args)]

    def cron(self):
        self.call("GET", "/api/health")  # brings the time
        with urllib.request.urlopen(only_local(BASE + "/cdn-cgi/handler/scheduled?cron=*/15+*+*+*+*"), timeout=60) as r:
            r.read()

    def _send(self, method, path, raw, key):
        req = urllib.request.Request(BASE + path, data=raw, method=method, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "loopboard-shake", "X-Shake-Now": str(self.now),
            "X-Shake-Second": "down" if self.second_down else "up"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            text = e.read()
            try:
                return e.code, json.loads(text or b"null")
            except ValueError:
                return e.code, text.decode(errors="replace")[:300]
        except OSError as e:
            return 0, str(e)

    def close(self):
        """Stops the Worker this started, by its own process group, with everything it started."""
        if self.dev is not None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.dev.pid, sig)
                    self.dev.wait(timeout=10)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
            self.dev = None
            self.log.close()
        if getattr(self, "db", None) is not None:
            self.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)
