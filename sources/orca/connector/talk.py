"""Speaks the connector contract (docs/contract.md) for a connector that sends messages and takes commands.

Nothing in here knows what the source is. Settings come from the environment, the same for every connector:
  LOOPBOARD_ADDRESS  the gateway's address
  LOOPBOARD_KEY      this connector's key
"""
import hashlib
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

TRIES, TIMEOUT = 3, 30
MAX_MESSAGES, MAX_BYTES = 100, 900_000  # the gateway takes 1,000,000 bytes
SKIPPED_MAX, REASON_MAX, ID_MAX = 50, 200, 200
LONGEST_WAIT = 60
LISTED_MAX = 5000


class SourceFailed(Exception):
    """The source cannot be read. The run failed, and nothing but its report is sent."""


class GatewayFailed(Exception):
    """The gateway refused the run or gave no usable answer."""


def iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def one_line(text, limit: int) -> str:
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def fingerprint(record: dict) -> str:
    body = {k: v for k, v in record.items() if k not in ("version", "fingerprint")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


class Refused(GatewayFailed):
    def __init__(self, status: int):
        super().__init__(f"the gateway refused the run ({status})")
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # the key never goes to another address


_OPENER = urllib.request.build_opener(_NoRedirect)


class Gateway:
    def __init__(self, address: str, key: str, agent: str, *, sleep=time.sleep):
        self.address, self.key, self.agent, self.sleep = address.rstrip("/"), key, agent, sleep

    def _call(self, method: str, path: str, body: dict | None) -> tuple[int, dict | None, float]:
        """(status, answer, seconds the gateway asks to wait). Status 0: nothing answered."""
        req = urllib.request.Request(self.address + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": self.agent})
        try:
            with _OPENER.open(req, timeout=TIMEOUT) as r:
                got = json.loads(r.read())
                return r.status, got if isinstance(got, dict) else None, 0
        except urllib.error.HTTPError as e:
            after = e.headers.get("Retry-After") or ""
            return e.code, None, int(after) if after.isdigit() else LONGEST_WAIT
        except (OSError, ValueError):
            return 0, None, 0

    def ask(self, method: str, path: str, body: dict | None = None, fits=lambda answer: True) -> dict:
        """The answer to one request, which goes at most three times, each time the same."""
        for n in range(1, TRIES + 1):
            status, answer, after = self._call(method, path, body)
            if status == 200 and answer is not None and fits(answer):
                return answer
            if 300 <= status < 500 and status != 429:
                raise Refused(status)
            if n < TRIES:
                self.sleep(min(after, LONGEST_WAIT) if status == 429 else 2 ** n)
        raise GatewayFailed(f"the gateway gave no usable answer ({status or 'no connection'})")

    def send(self, messages: list[dict]) -> list[dict]:
        """One result per message."""
        return self.ask("POST", "/messages", {"messages": messages},
                        lambda a: isinstance(a.get("results"), list) and len(a["results"]) == len(messages))["results"]

    def listing(self, started: float, records: list[dict], unread, complete: bool) -> dict[str, int]:
        """Say what is open. Returns the records the gateway asks for, with the version it holds."""
        [said] = self.send([_message("listing", listing={
            "started_at": iso(started), "complete": complete, "unread": sorted(unread)[:LISTED_MAX],
            "records": [{"id": r["id"], "fingerprint": r["fingerprint"]} for r in records]})])
        if said.get("status") != "accepted":
            raise GatewayFailed(one_line(f"the gateway did not use the listing: {said.get('reason') or said.get('status')}", REASON_MAX))
        if said.get("held"):
            print(f"the gateway holds the listing: it would close {said['held']} records", file=sys.stderr)
        return {a["id"]: a.get("version", 0) for a in said.get("send", ())}

    def changed(self, records: list[dict]) -> dict[str, str]:
        """Send records. Returns those the gateway set aside, with its reason."""
        aside = {}
        for part in _requests([_message("record.changed", record=r) for r in records]):
            for m, said in zip(part, self.send(part)):
                if said.get("status") not in ("accepted", "older"):
                    aside[m["record"]["id"]] = str(said.get("reason") or "set aside by the gateway")
        return aside


def _message(kind: str, **part) -> dict:
    return {"contract": 1, "id": secrets.token_hex(16), "type": kind, **part}


def _requests(messages: list[dict]):
    part, size = [], 0
    for m in messages:
        n = len(json.dumps(m)) + 2
        if part and (len(part) == MAX_MESSAGES or size + n > MAX_BYTES):
            yield part
            part, size = [], 0
        part.append(m)
        size += n
    if part:
        yield part


def stamped(record: dict, version: int) -> dict:
    return {**record, "version": version, "fingerprint": fingerprint(record)}


def report(gateway: Gateway, run: dict, *, every_minutes: int, started: float) -> dict:
    """The run's report, last. If it can't be sent it is dropped."""
    run = run | {"every_minutes": every_minutes, "started_at": iso(started)}
    try:
        gateway.send([_message("run.report", run=run)])
    except GatewayFailed as e:
        print(f"run report not sent: {e}", file=sys.stderr)
    return run


def outcome(records: int, skipped: dict[str, str]) -> dict:
    if not skipped:
        return {"outcome": "good", "records": records}
    return {"outcome": "partly_good", "records": records, "skipped_total": len(skipped), "skipped": [
        {"id": one_line(i, ID_MAX), "reason": one_line(why, REASON_MAX)} for i, why in list(skipped.items())[:SKIPPED_MAX]]}
