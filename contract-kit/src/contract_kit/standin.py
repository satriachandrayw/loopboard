"""A stand-in gateway: every rule of docs/contract.md in memory, to test a connector against and to test the kit itself.

It is not the gateway. It stores nothing on disk and has no board behind it. `faults` switches single rules off, so a test
can show that the kit notices a gateway that breaks them.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import schema

OPEN = ("backlog", "todo", "in_progress", "blocked", "review")
MAX_BYTES = 1_000_000
MAX_MESSAGES = 100
MARGIN = 300  # seconds two clocks may differ
LEASE = 300
COMMAND_AGE = 24 * 3600
WATCH = 14 * 86400
HELD_OVER, HELD_SHARE = 2, 0.20
IGNORED_MAX = 20
ENDED = ("delivered", "acted", "not_sent")


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


class Refused(Exception):
    """The whole request gets this status and nothing of it is stored."""

    def __init__(self, status: int, error: str, detail: str = ""):
        super().__init__(detail or error)
        self.status, self.body = status, {"error": error, "detail": detail or error}


class Source:
    def __init__(self, can_look_up: bool = True, commands=()):
        self.can_look_up, self.accepts = can_look_up, set(commands)
        self.answers: dict[str, dict] = {}  # message id -> the answer it got
        self.records: dict[str, dict] = {}  # id -> version, fingerprint (None: not there any more), open, at
        self.listed_at: float | None = None
        self.commands: list[dict] = []
        self.report: dict | None = None
        self.report_started: float | None = None


class Gateway:
    def __init__(self, keys: dict[str, str], *, clock: Callable[[], float], faults=()):
        self.keys, self.clock, self.faults = keys, clock, set(faults)
        self.skew = 0.0
        self.sources: dict[str, Source] = {name: Source() for name in keys.values()}
        self.lock = threading.RLock()

    def now(self) -> float:
        return self.clock() + self.skew

    def source(self, auth: str | None) -> Source:
        name = self.keys.get((auth or "").removeprefix("Bearer "))
        if name is None and "any_key" in self.faults:
            name = next(iter(self.sources))
        if name is None or not (auth or "").startswith("Bearer "):
            raise Refused(401, "unknown_key")
        return self.sources[name]

    # --- messages ---

    def messages(self, src: Source, body) -> dict:
        if isinstance(body, dict) and body.get("type") == "run.report" and "messages" not in body:
            if wrong := schema.problems("message", body):
                raise Refused(422, "wrong_format", wrong[0])
            self.take_in(src, body)
            return {"accepted": True}
        if wrong := schema.problems("request", body):
            raise Refused(422, "wrong_format", wrong[0])
        if "all_or_nothing" in self.faults and any(schema.problems("message", m) for m in body["messages"]):
            raise Refused(422, "wrong_format", "one message is wrong")
        return {"results": [self.take_in(src, m) for m in body["messages"]]}

    def take_in(self, src: Source, msg) -> dict:
        mid = msg.get("id") if isinstance(msg, dict) else None
        mid = mid if isinstance(mid, str) and 0 < len(mid) <= 64 else None
        head = {"id": mid} if mid else {}
        if mid in src.answers and "no_repeat_check" not in self.faults:
            first = src.answers[mid]
            if "forgets_the_answer" in self.faults:
                first = {"id": mid, "status": "accepted"}
            return {**first, "repeat": True}
        wrong = schema.problems("message", msg)
        odd = schema.unknown("message", msg) if not wrong else []
        if odd and "refuses_unknown" in self.faults:
            wrong = [f"{odd[0]}: unknown field"]
        if wrong:
            out = {"status": "set_aside", "reason": wrong[0]}
            if "bad_reads_as_accepted" in self.faults:
                out = {"status": "accepted"}
        else:
            out = getattr(self, "_" + msg["type"].replace(".", "_"))(src, msg)
        if odd:
            out["ignored"] = odd[:IGNORED_MAX]
        out = head | out
        if mid:
            src.answers[mid] = out
        return out

    def _older(self, held: dict | None, version: int) -> dict | None:
        if held and version < held["version"] and "last_wins" not in self.faults:
            return {"status": "older", "version": held["version"]}
        return None

    def _record_changed(self, src: Source, msg: dict) -> dict:
        r = msg["record"]
        held = src.records.get(r["id"])
        if (old := self._older(held, r["version"])) is not None:
            return old
        if held and held["version"] == r["version"] and "tie_keeps_first" in self.faults:
            return {"status": "accepted"}
        src.records[r["id"]] = {"version": r["version"], "fingerprint": r["fingerprint"], "at": self.now(),
                                "open": r["kind"] == "context" or r["state"] in OPEN}
        return {"status": "accepted"}

    def _record_gone(self, src: Source, msg: dict) -> dict:
        r = msg["record"]
        held = src.records.get(r["id"])
        if (old := self._older(held, r["version"])) is not None:
            return old
        if "forgets_gone" in self.faults:
            src.records.pop(r["id"], None)
        else:
            src.records[r["id"]] = {"version": r["version"], "fingerprint": None, "at": self.now(), "open": False}
        return {"status": "accepted"}

    def _run_report(self, src: Source, msg: dict) -> dict:
        run = msg["run"]
        started = epoch(run["started_at"]) if "started_at" in run else None
        if started is not None and started > self.now() + MARGIN and "future_report_counts" not in self.faults:
            started = None  # a wrong clock must not make every later report look old
        if started is not None and src.report_started is not None and started < src.report_started \
                and "late_report_wins" not in self.faults:
            return {"status": "older"}
        src.report, src.report_started = run, started
        return {"status": "accepted"}

    def _listing(self, src: Source, msg: dict) -> dict:
        got = msg["listing"]
        started, now = epoch(got["started_at"]), self.now()
        if started > now + MARGIN and "future_listing" not in self.faults:
            return {"status": "set_aside", "reason": "listing.started_at is in the future: the connector's clock is wrong"}
        listed = {x["id"]: x["fingerprint"] for x in got["records"]}
        if len(listed) != len(got["records"]):
            return {"status": "set_aside", "reason": "listing.records names an id twice"}
        unread = set(got.get("unread", ()))
        if (both := unread & listed.keys()) and "unread_and_read" not in self.faults:
            return {"status": "set_aside", "reason": f"listing.unread names a record that listing.records names too: {min(both)}"[:300]}
        if "closes_unread" in self.faults:
            unread = set()
        if src.listed_at is not None and started < src.listed_at and "older_listing" not in self.faults:
            return {"status": "older"}
        src.listed_at = started
        send = []
        for rid, fingerprint in listed.items():
            held = src.records.get(rid)
            if held and held["at"] > started and "asks_newer" not in self.faults:
                continue  # this listing may have been read before that message
            if held is None or held["fingerprint"] != fingerprint:
                send.append({"id": rid, **({"version": held["version"]} if held else {})})
        if "asks_nothing" in self.faults:
            send = []
        out = {"status": "accepted", "send": send, "closed": 0, "held": 0}
        if not got["complete"] and "partial_closes" not in self.faults:
            return out
        now_open = {rid: r for rid, r in src.records.items() if r["open"]}
        late = MARGIN if "no_margin" not in self.faults else 0
        away = [rid for rid, r in now_open.items() if rid not in listed and rid not in unread
                and (r["at"] <= started - late or "closes_newer" in self.faults)]
        if len(away) > HELD_OVER and len(away) > HELD_SHARE * len(now_open) and "no_share_guard" not in self.faults:
            return {**out, "held": len(away)}
        for rid in away:
            src.records[rid] |= {"open": False, "fingerprint": None}
        return {**out, "closed": len(away)}

    # --- commands ---

    def give(self, src: Source, command: dict) -> dict:
        now = self.now()
        c = {"id": "c_" + secrets.token_hex(8), "at": iso(now), "expires_at": iso(now + COMMAND_AGE), **command}
        src.commands.append({"out": c, "status": "waiting", "lease": None, "until": 0.0, "expires": now + COMMAND_AGE})
        return c

    def _tidy(self, src: Source, c: dict) -> None:
        """What time alone does to a command."""
        now = self.now()
        if c["status"] in ENDED or now < c["until"]:
            return
        if c["lease"] is not None:  # a run took it and never said what became of it
            c["lease"] = None
            if src.can_look_up:
                c["status"] = "unsure"
        if now >= c["expires"] and (c["status"] != "unsure" or "unsure_expires" in self.faults):
            c["status"] = "not_sent"

    def _offered(self, src: Source, c: dict) -> bool:
        return c["status"] == "waiting" or c["status"] == "unsure" and (src.can_look_up or "offers_unsure" in self.faults)

    def take(self, src: Source, body) -> dict:
        if wrong := schema.problems("take", body):
            raise Refused(422, "wrong_format", wrong[0])
        now, out, busy = self.now(), [], set()
        for c in src.commands:
            self._tidy(src, c)
            about = c["out"].get("record")
            if not self._offered(src, c):
                if c["status"] == "unsure" and now < c["until"]:
                    busy.add(about)  # its run is acting right now
                continue
            first = about is None or about not in busy or "no_order" in self.faults
            busy.add(about)
            if not first or (now < c["until"] and "no_lease" not in self.faults) or len(out) >= body.get("limit", 10):
                continue
            c["lease"], c["until"] = secrets.token_hex(8), now + (LEASE if "never_free" not in self.faults else 10**9)
            out.append({**c["out"], "lease": c["lease"], "lease_seconds": LEASE,
                        **({"unsure": True} if c["status"] == "unsure" else {})})
        return {"commands": out}

    def report(self, src: Source, cid: str, body) -> dict:
        pools = self.sources.values() if "shares_commands" in self.faults else [src]
        c = next((c for s in pools for c in s.commands if c["out"]["id"] == cid), None)
        if c is None:
            raise Refused(404, "unknown_command")
        if wrong := schema.problems("command_report", body):
            raise Refused(422, "wrong_format", wrong[0])
        self._tidy(src, c)
        said, mine = body["status"], body.get("lease") == c["lease"] and self.now() < c["until"]
        if said in ("delivered", "acted"):
            if c["status"] not in ("delivered", "acted"):
                c |= {"delivered_at": self.now(), "link": body.get("link"), "ref": body.get("ref")}
            if c["status"] != "acted":
                c["status"] = said
        elif c["status"] not in ENDED:
            if not mine and "old_lease_counts" not in self.faults:
                raise Refused(409, "lease_over", "another run may hold this command: leave it alone")
            if said == "not_sent":
                c["status"] = said
            elif said == "unsure":
                c["status"] = said  # still held: the run may be about to act
            else:
                c["lease"], c["until"] = None, 0.0
        return {"status": c["status"]}

    def delivered(self, src: Source) -> dict:
        rows = [c for c in src.commands if c["status"] == "delivered" and self.now() - c["delivered_at"] <= WATCH]
        return {"commands": [
            {"id": c["out"]["id"], "kind": c["out"]["kind"], "delivered_at": iso(c["delivered_at"]),
             **{k: v for k in ("link", "ref") if (v := c.get(k))},
             **({"record": c["out"]["record"]} if "record" in c["out"] else {})}
            for c in sorted(rows, key=lambda c: -c["delivered_at"])]}

    # --- the address only a test may use (contract-kit/README.md) ---

    def hook(self, name: str, body: dict) -> dict:
        if name == "reset":
            self.skew = 0.0
            for who, said in body["connectors"].items():
                self.sources[who] = Source(said.get("can_look_up", False), said["commands"])
            return {}
        if name == "clock":
            self.skew += body["advance_seconds"]
            return {}
        if name == "command":
            return self.give(self.sources[body["connector"]], body["command"])
        raise Refused(404, "unknown_path")

    def handle(self, method: str, path: str, auth: str | None, raw: bytes) -> tuple[int, dict]:
        try:
            if len(raw) > MAX_BYTES:
                raise Refused(413, "too_large")
            try:
                body = json.loads(raw) if raw else None
            except ValueError:
                raise Refused(422, "not_json") from None
            with self.lock:
                if path.startswith("/kit/"):
                    return 200, self.hook(path.removeprefix("/kit/"), body)
                src = self.source(auth)
                if (method, path) == ("POST", "/messages"):
                    return 200, self.messages(src, body)
                if (method, path) == ("POST", "/commands/take"):
                    return 200, self.take(src, body)
                if (method, path) == ("GET", "/commands/delivered"):
                    return 200, self.delivered(src)
                if method == "POST" and (m := re.fullmatch(r"/commands/([A-Za-z0-9_-]+)/report", path)):
                    return 200, self.report(src, m.group(1), body)
            raise Refused(404, "unknown_path")
        except Refused as e:
            return e.status, e.body


class Server:
    """A gateway behind a local address. `answer(method, path, headers, raw)` returns (status, body), or (status, body,
    headers), or None to close the connection without an answer."""

    def __init__(self, answer, port: int = 0):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _do(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                got = answer(self.command, self.path, self.headers, raw)
                if got is None:
                    self.close_connection = True
                    self.connection.close()
                    return
                data = json.dumps(got[1]).encode()
                self.send_response(got[0])
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for name, value in (got[2] if len(got) > 2 else {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _do

            def log_message(self, *a):
                pass

            def finish(self):
                try:
                    super().finish()
                except (OSError, ValueError):
                    pass

        class Quiet(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *a):
                pass

        self.http = Quiet(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


def serve(gateway: Gateway, port: int = 0) -> Server:
    return Server(lambda method, path, headers, raw: gateway.handle(method, path, headers.get("Authorization"), raw), port)
