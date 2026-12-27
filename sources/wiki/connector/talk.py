"""Speaks the connector contract (docs/contract.md) for a connector that sends messages and takes no commands.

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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # the key never goes to another address


_OPENER = urllib.request.build_opener(_NoRedirect)


class Gateway:
    def __init__(self, address: str, key: str, agent: str, *, sleep=time.sleep):
        self.address, self.key, self.agent, self.sleep = address.rstrip("/"), key, agent, sleep

    def _post(self, body: dict) -> tuple[int, dict | None, float]:
        """(status, answer, seconds the gateway asks to wait). Status 0: nothing answered."""
        req = urllib.request.Request(self.address + "/messages", method="POST", data=json.dumps(body).encode(), headers={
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

    def send(self, messages: list[dict]) -> list[dict]:
        """One result per message. The same request, with the same ids, goes at most three times."""
        for n in range(1, TRIES + 1):
            status, answer, after = self._post({"messages": messages})
            results = (answer or {}).get("results")
            if status == 200 and isinstance(results, list) and len(results) == len(messages):
                return results
            if 300 <= status < 500 and status != 429:
                raise GatewayFailed(f"the gateway refused the run ({status})")
            if n < TRIES:
                self.sleep(min(after, LONGEST_WAIT) if status == 429 else 2 ** n)
        raise GatewayFailed(f"the gateway gave no usable answer ({status or 'no connection'})")

    def listing(self, started: float, records: list[dict], unread, complete: bool) -> dict[str, int]:
        """Say what is open. Returns the records the gateway asks for, with the version it holds."""
        [said] = self.send([_message("listing", listing={
            "started_at": iso(started), "complete": complete, "unread": sorted(unread),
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


def run(gateway: Gateway, read, *, every_minutes: int, clock=time.time) -> dict:
    """One whole run: read, list, send what the gateway asks for, report. Returns the report.

    `read()` gives (records without version and fingerprint, {id: reason} of the ones it could not read, whether it saw every
    record there is), or raises SourceFailed. The version is the time of reading: a record made of several files has no change
    time of its own, and of two runs the one that read later is then the newer."""
    started = clock()
    try:
        records, unread, complete = read()
        if unread and not records:
            raise SourceFailed(f"no record could be read: {next(iter(unread.values()))}")
        for r in records:
            r |= {"version": int(started * 1000), "fingerprint": fingerprint(r)}
        asked = gateway.listing(started, records, unread, complete)
        aside = gateway.changed([r | {"version": max(r["version"], asked[r["id"]])} for r in records if r["id"] in asked])
        skipped = {**unread, **aside}
        report = {"outcome": "partly_good" if skipped else "good", "records": len(records) - len(aside)}
        if skipped:
            report |= {"skipped_total": len(skipped), "skipped": [
                {"id": one_line(i, ID_MAX), "reason": one_line(why, REASON_MAX)} for i, why in list(skipped.items())[:SKIPPED_MAX]]}
    except (SourceFailed, GatewayFailed) as e:
        report = {"outcome": "failed", "reason": one_line(e, REASON_MAX)}
    except Exception as e:  # noqa: BLE001 - whatever stops a run, the board hears that it failed
        report = {"outcome": "failed", "reason": f"the connector stopped with an error ({type(e).__name__})"}
    report |= {"every_minutes": every_minutes, "started_at": iso(started)}
    try:
        gateway.send([_message("run.report", run=report)])
    except GatewayFailed as e:
        print(f"run report not sent: {e}", file=sys.stderr)
    return report
