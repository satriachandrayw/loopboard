"""Connector for a made-up library desk. Standard library only, one run per start.

Each run: read the desk's export of book requests, send them to the gateway
(a listing first, then the records the listing asks for), carry out the owner's
notes by appending each one to the desk's message book, and send the run report.

Settings come from the environment:
  LOOPBOARD_ADDRESS  the gateway's address, e.g. https://gateway.example
  LOOPBOARD_KEY      this connector's key
  DESK_SOURCE        the desk's export: a JSON file with a "requests" list
  DESK_BOOK          the desk's message book: a text file, one line per note
"""

import datetime as dt
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

ADDRESS = os.environ.get("LOOPBOARD_ADDRESS", "").rstrip("/")
KEY = os.environ.get("LOOPBOARD_KEY", "")
SOURCE = os.environ.get("DESK_SOURCE", "desk.json")
BOOK = os.environ.get("DESK_BOOK", "desk-book.txt")

USER_AGENT = "library-desk-example-connector/0.1"
EVERY_MINUTES = 15
RECENT = dt.timedelta(days=2)  # finished requests this recent are named in the listing
OPEN = {"backlog", "todo", "in_progress", "blocked", "review"}
STATES = {  # the desk's words -> the board's words
    "new": "todo",
    "working": "in_progress",
    "waiting": "blocked",
    "done": "done",
    "dropped": "canceled",
}


class Unreadable(Exception):
    """One request cannot be read. It is skipped and named in the report."""


class Refused(Exception):
    """The gateway refused a request with this status code."""

    def __init__(self, status):
        super().__init__(f"gateway refused with status {status}")
        self.status = status


class NoAnswer(Exception):
    """The gateway gave no usable answer after three tries."""


class SourceFailed(Exception):
    """The desk cannot be read at all, or no request in it can be read."""


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    """A time with an offset, such as 2026-12-26T09:30:00Z. Raises ValueError without one."""
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("time has no offset")
    return t


def cut(text, limit):
    """Shorten to at most limit characters, ending with an ellipsis."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def new_id():
    """A random message id: never reused, never worked out from content."""
    return secrets.token_hex(8)


def fingerprint(rec):
    """Short code for the content: sorted-key JSON without version and fingerprint, SHA-256, 32 hex."""
    body = {k: v for k, v in rec.items() if k not in ("version", "fingerprint")}
    text = json.dumps(body, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def to_record(raw, started):
    """Turn one request of the export into a contract record. Raises Unreadable."""
    if not isinstance(raw, dict):
        raise Unreadable("not an object")
    rid = str(raw.get("id", "")).strip()
    if not rid:
        raise Unreadable("no id")
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise Unreadable("title is missing")
    desk_state = raw.get("state")
    if desk_state not in STATES:
        raise Unreadable(f"unknown state {desk_state!r}")
    try:
        touched = parse_time(raw["last_activity_at"]) if raw.get("last_activity_at") else started
    except (ValueError, TypeError):
        raise Unreadable("last_activity_at is not a time with an offset")

    state = STATES[desk_state]
    rec = {
        "id": rid,
        "version": int(touched.timestamp()),
        "fingerprint": "",
        "kind": "request",
        "title": cut(title.strip(), 300),
        "state": state,
        "source_state": desk_state,
        "last_activity_at": iso(touched),
        "addresses": ["desk:" + rid],
    }
    if state in OPEN:
        # Staff at the desk, or the desk's agent. Never "human:", which is the owner.
        rec["waits_on"] = "agent:desk-helper" if raw.get("assignee") == "agent" else "source:desk-staff"
    if state == "blocked":
        rec["blocked_reason"] = "other"
    url = raw.get("url")
    if url:
        if not (isinstance(url, str) and url.startswith(("https://", "http://")) and " " not in url):
            raise Unreadable("url is not a web address")
        rec["url"] = url
    if raw.get("text"):
        rec["text"] = cut(str(raw["text"]), 16000)
    rec["fingerprint"] = fingerprint(rec)
    return rec


def read_export():
    """The desk's requests. Raises OSError or ValueError when the desk cannot be read."""
    with open(SOURCE, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data.get("requests"), list):
        raise ValueError("export has no requests list")
    return data["requests"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not follow redirects, so the key never goes anywhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def call(path, body):
    """One POST. Returns (status, parsed JSON or None, headers). Raises OSError when there is no answer."""
    request = urllib.request.Request(
        ADDRESS + path,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": "Bearer " + KEY,
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with OPENER.open(request, timeout=30) as resp:
            status, raw, headers = resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as err:
        status, raw, headers = err.code, err.read(), err.headers
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = None
    return status, parsed, headers


def retry_after(headers):
    try:
        return int(headers.get("Retry-After", 60))
    except (TypeError, ValueError):
        return 60


def results_fit(count):
    """An answer must hold one result per message that was sent."""
    return lambda answer: isinstance(answer.get("results"), list) and len(answer["results"]) == count


def send(path, body, fits=lambda answer: True):
    """POST one request and return its JSON answer.

    No answer, an answer that does not fit, a 429 and a 5xx are sent again with
    the same body (the same message ids), at most three times in all. Any other
    refusal raises Refused at once.
    """
    wait = 2
    for attempt in range(3):
        try:
            status, parsed, headers = call(path, body)
            why = f"status {status}"
        except OSError as err:
            status, parsed, headers, why = None, None, {}, f"no answer ({type(err).__name__})"
        if status == 200 and isinstance(parsed, dict) and fits(parsed):
            return parsed
        if status == 200:
            status, why = None, "answer does not fit the request"
        if status is not None and status != 429 and status < 500:
            raise Refused(status)
        if attempt < 2:
            if status == 429:
                delay = retry_after(headers)
            else:
                delay = wait
                wait *= 2
            print(f"{path}: {why}; again in {delay} s", file=sys.stderr)
            time.sleep(min(delay, 60))
    raise NoAnswer(f"{path}: {why}")


def send_listing(started, listed, unread, complete):
    """Send the listing, alone in its request. Returns the records the gateway asks for."""
    listing = {
        "started_at": iso(started),
        "complete": complete,
        "records": [{"id": r["id"], "fingerprint": r["fingerprint"]} for r in listed],
        "unread": unread,
    }
    message = {"contract": 1, "id": new_id(), "type": "listing", "listing": listing}
    answer = send("/messages", {"messages": [message]}, results_fit(1))
    result = answer["results"][0]
    if result.get("status") != "accepted":
        raise SourceFailed(f"the gateway did not use the listing: {result.get('reason') or result.get('status')}")
    print(f"listing: closed {result.get('closed', 0)}, held {result.get('held', 0)}", file=sys.stderr)
    return result.get("send", [])


def send_changes(records):
    """Send record.changed for each record, in order, 100 to a request.

    Returns (number accepted, skipped entries). A record the gateway sets aside
    is skipped, and not sent again in this run.
    """
    accepted, skipped = 0, []
    for start in range(0, len(records), 100):
        batch = records[start:start + 100]
        messages = [
            {"contract": 1, "id": new_id(), "type": "record.changed", "record": r} for r in batch
        ]
        try:
            answer = send("/messages", {"messages": messages}, results_fit(len(messages)))
        except NoAnswer as err:
            print(err, file=sys.stderr)  # the next run's listing asks for these again
            skipped += [{"id": r["id"], "reason": "gateway gave no answer"} for r in batch]
            continue
        for record, result in zip(batch, answer["results"]):
            status = result.get("status")
            if status == "accepted":
                accepted += 1
            elif status != "older":  # set_aside, or a status this connector does not know
                reason = str(result.get("reason") or "set aside by the gateway")
                skipped.append({"id": record["id"], "reason": cut(reason, 200)})
    return accepted, skipped


def already_in_book(cid):
    if not os.path.exists(BOOK):
        return False
    with open(BOOK, encoding="utf-8") as book:
        return any(line.split("\t", 1)[0] == cid for line in book)


def report_command(cid, lease, status, evidence, reason=None):
    body = {"contract": 1, "status": status, "lease": lease, "evidence": cut(evidence, 300)}
    if reason:
        body["reason"] = reason
    try:
        send(f"/commands/{cid}/report", body)
    except (Refused, NoAnswer) as err:
        print(f"command {cid}: report not accepted: {err}", file=sys.stderr)


def carry_out(cmd, by_id, taken):
    """Carry out one note: append it to the desk's book, once. Then report what became of it."""
    cid, lease = str(cmd.get("id", "")), cmd.get("lease")
    if cmd.get("kind") != "note":
        return report_command(cid, lease, "not_sent", "this desk takes notes only", "unknown_command")
    # can_look_up is true: the book is searched by command id before anything is written.
    if already_in_book(cid):
        return report_command(cid, lease, "delivered", "already in the desk's book")
    if parse_time(cmd["expires_at"]) <= now():
        return report_command(cid, lease, "not_sent", "the note is past its expiry", "too_old")
    record_id = cmd.get("record")
    desk_request = by_id.get(record_id) if record_id else None
    if desk_request is None:
        return report_command(cid, lease, "not_sent", "no request of this desk has that id", "record_not_found")
    if desk_request.get("state") == "done":
        return report_command(cid, lease, "not_sent", "the request is already done", "record_done")
    if desk_request.get("state") == "dropped":
        return report_command(cid, lease, "not_sent", "the request was dropped", "record_canceled")
    if time.monotonic() - taken > cmd.get("lease_seconds", 0) - 60:
        return None  # too little of the hold is left: a later run gets the note
    line = " ".join(str(cmd.get("text", "")).split())  # one line, no tabs
    try:
        with open(BOOK, "a", encoding="utf-8") as book:
            book.write(f"{cid}\t{record_id}\t{line}\n")
    except OSError as err:
        return report_command(cid, lease, "waiting", f"book not writable ({type(err).__name__})", "source_down")
    report_command(cid, lease, "delivered", f"written to the desk's book on request {record_id}")


def take_commands():
    try:
        answer = send("/commands/take", {"contract": 1, "limit": 5})
    except NoAnswer as err:
        print(err, file=sys.stderr)  # nothing taken; the next run takes them
        return []
    return answer.get("commands", [])


def sync(started):
    """Read the desk, send its requests, carry out the notes. Returns the run report."""
    raws = read_export()
    records, skipped = [], []
    unread, nameless = [], False
    for raw in raws:
        try:
            records.append(to_record(raw, started))
        except Unreadable as err:
            rid = str(raw.get("id") or "").strip() if isinstance(raw, dict) else ""
            if 0 < len(rid) <= 200:
                unread.append(rid)  # the gateway leaves it as it is
            else:
                nameless = True  # nobody can tell which record this is, so the listing is not complete
            skipped.append({"id": cut(rid or "?", 200), "reason": str(err)})
    if raws and not records:
        raise SourceFailed("no request in the desk can be read")

    # Open requests, and finished ones that are recent enough to say how they ended.
    listed = [
        r for r in records
        if r["state"] in OPEN or started - parse_time(r["last_activity_at"]) <= RECENT
    ]
    sends = send_listing(started, listed, unread, complete=not nameless)

    by_id = {r["id"]: r for r in listed}
    changes = []
    for asked in sends:
        rec = by_id.get(asked.get("id"))
        if rec is not None:
            changes.append({**rec, "version": max(rec["version"], asked.get("version", 0))})
    _, set_aside = send_changes(changes)
    skipped += set_aside

    raw_by_id = {str(r.get("id")): r for r in raws if isinstance(r, dict)}
    taken = time.monotonic()  # the hold counts from the request
    for cmd in take_commands():
        carry_out(cmd, raw_by_id, taken)

    run = {
        "outcome": "good",
        "records": len(records) - len(set_aside),
        "unchanged": False,
        "every_minutes": EVERY_MINUTES,
    }
    if skipped:
        run.update(outcome="partly_good", skipped=skipped[:50], skipped_total=len(skipped))
    return run


def failed(reason):
    return {"outcome": "failed", "reason": cut(reason, 200), "every_minutes": EVERY_MINUTES}


def send_report(run):
    """The run's report, last. If it cannot be sent it is dropped; the next run sends its own."""
    message = {"contract": 1, "id": new_id(), "type": "run.report", "run": run}
    try:
        send("/messages", message)
    except (Refused, NoAnswer) as err:
        print(f"report not accepted: {err}", file=sys.stderr)


def main():
    started = now()
    try:
        run = sync(started)
    except OSError:
        run = failed("the desk's export cannot be read")
    except ValueError:
        run = failed("the desk's export is not valid JSON")
    except SourceFailed as err:
        run = failed(str(err))
    except Refused as err:
        run = failed(f"gateway refused the run (status {err.status})")
    except NoAnswer:
        run = failed("gateway did not answer")
    except Exception as err:  # anything else still gets a report
        run = failed(f"connector error: {type(err).__name__}")
    run["started_at"] = iso(started)
    send_report(run)
    return 1 if run["outcome"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
