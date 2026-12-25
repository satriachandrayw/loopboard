"""A small connector with its adapter, for the kit's own tests. TOY_FAULT names one rule it breaks.

It remembers which fingerprint the gateway accepted for each record. contract-kit/example/ has one that remembers nothing.
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(os.environ["KIT_DIR"])
SOURCE, DONE, MEMORY = HERE / "source.json", HERE / "done.txt", HERE / "memory.json"
FAULT = os.environ.get("TOY_FAULT", "")
LOOKS = os.environ.get("TOY_LOOKS", "yes") == "yes"
OPEN = ("todo", "in_progress")


def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default


# --- the gateway ---


def call(method, path, body=None):
    """(status, answer) after at most three tries; status 0 when nothing answered."""
    status, answer = 0, {}
    for attempt in range(1 if FAULT == "no_retry" else 3):
        if FAULT == "new_ids_on_retry" and attempt and body and "messages" in body:
            for m in body["messages"]:
                m["id"] = uuid.uuid4().hex
        req = urllib.request.Request(os.environ["LOOPBOARD_ADDRESS"] + path, method=method, headers={
            "Authorization": f"Bearer {os.environ['LOOPBOARD_KEY']}", "Content-Type": "application/json",
            **({} if FAULT == "no_agent" else {"User-Agent": "toy/1"})}, data=json.dumps(body).encode() if body else None)
        wait = 0.2 * 2 ** attempt
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            status = e.code
            if status == 429 and FAULT != "hurries":
                wait = int(e.headers.get("Retry-After") or 60)
            elif status < 500 and status != 429:
                return status, {}
        except (OSError, ValueError):
            status = 0
        time.sleep(wait)
    return status, answer


class GatewayDown(Exception):
    pass


def send(messages):
    out = []
    size = 1000 if FAULT == "large_requests" else 100
    for i in range(0, len(messages), size):
        status, answer = call("POST", "/messages", {"messages": messages[i:i + size]})
        if status != 200:
            raise GatewayDown(f"HTTP {status}")
        out += answer["results"]
    return out


def message(kind, **part):
    mid = uuid.uuid4().hex
    if FAULT == "id_from_content":
        mid = hashlib.sha256(json.dumps(part, sort_keys=True).encode()).hexdigest()[:32]
    return {"contract": 1, "id": mid, "type": kind, **part}


# --- one run ---


def record(r):
    out = {"id": r["id"], "kind": "work", "title": r["title"], "state": r["state"], "addresses": [f"toy:{r['id']}"]}
    if r["state"] in OPEN:
        out["waits_on"] = "agent:toy"
    if FAULT == "unknown_field":
        out["titel"] = "x"
    code = hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()[:32]
    if FAULT == "same_fingerprint":
        code = r["id"]
    if FAULT == "time_in_fingerprint":
        code = str(time.time_ns())
    return {**out, "version": r["changed"] if FAULT != "version_falls" else 4 * 10**15 - time.time_ns() // 1000, "fingerprint": code}


def run(listing):
    skipped, found, memory = {}, {}, read(MEMORY, {})
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    report = {"outcome": "good", "every_minutes": 15, "started_at": started}
    source = read(SOURCE, {})
    if source.get("down") and FAULT != "down_is_empty":
        report |= {"outcome": "failed", "reason": "the source does not answer"}
        if FAULT == "failure_is_good":
            report = {"outcome": "good", "started_at": started}
        return finish(report)
    for r in [] if source.get("down") else source["records"]:
        if r.get("broken"):
            if FAULT == "stops_at_bad":
                return finish({"outcome": "failed", "reason": f"record {r['id']} cannot be read"})
            skipped[r["id"]] = "it cannot be read"
        else:
            found[r["id"]] = record(r)

    def deliver(records):
        if not records:
            return
        for r, got in zip(records, send([message("record.changed", record=r) for r in records])):
            if FAULT == "forgets_failures" or got["status"] in ("accepted", "older"):
                memory[r["id"]] = r["fingerprint"]
            else:
                skipped[r["id"]] = got.get("reason", got["status"])
                if FAULT == "loops_on_set_aside":
                    send([message("record.changed", record=r) for _ in range(2)])

    try:
        if FAULT == "bad_is_gone" and skipped:
            send([message("record.gone", record={"id": i, "version": int(time.time() * 1000)}) for i in skipped])
        new = [r for r in found.values() if (r["fingerprint"] != memory.get(r["id"]) or FAULT == "sends_all")
               and (r["state"] in OPEN or r["id"] in memory)]
        if FAULT == "forgets_failures":
            memory.update({r["id"]: r["fingerprint"] for r in new})
            MEMORY.write_text(json.dumps(memory))
        deliver(new)
        if listing and FAULT != "no_listing":
            is_open = [r for r in found.values() if r["state"] in OPEN]
            unread = [i for i, why in skipped.items() if i not in found]
            [got] = send([message("listing", listing={
                "started_at": started, "complete": True, "unread": unread if FAULT != "always_complete" else [],
                "records": [{"id": r["id"], "fingerprint": r["fingerprint"]} for r in is_open]})])
            if got["status"] != "accepted" and FAULT != "ignores_listing_answer":
                raise GatewayDown(f"the listing got {got['status']}")
            asked = {x["id"]: x.get("version", 0) for x in got.get("send", ()) if x["id"] not in skipped}
            if FAULT != "ignores_send":
                deliver([{**found[i], "version": found[i]["version"] if FAULT == "ignores_held_version" else max(found[i]["version"], v)}
                         for i, v in asked.items()])
        MEMORY.write_text(json.dumps(memory))
        commands(found)
    except GatewayDown as e:
        return finish({"outcome": "failed", "reason": f"the gateway does not take it: {e}"})
    if skipped and FAULT != "hides_skipped":
        report |= {"outcome": "partly_good", "skipped": [{"id": i, "reason": why[:200]} for i, why in skipped.items()],
                   "skipped_total": len(skipped)}
    finish({**report, "records": len([i for i in found if i not in skipped and found[i]["state"] in OPEN])})


def finish(report):
    if FAULT != "no_report" and report.get("reason") != "the gateway does not take it: HTTP 401":
        call("POST", "/messages", {"messages": [message("run.report", run=report)]})


def commands(found):
    status, got = call("POST", "/commands/take", {"contract": 1, "limit": 5})
    for c in got.get("commands", ()):
        carry_out(c, found)


def carry_out(c, found):
    def say(what, evidence, **more):
        return call("POST", f"/commands/{c['id']}/report", {"contract": 1, "status": what, "lease": c["lease"], "evidence": evidence, **more})[0]
    if c["kind"] != "note" and FAULT != "guesses_commands":
        return say("not_sent", "this connector does not know it", reason="unknown_command")
    if LOOKS and FAULT != "never_looks" and c["id"] in (DONE.read_text().split() if DONE.exists() else ()):
        return say("delivered", "it was there already")
    if c["expires_at"] < time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) and FAULT != "acts_when_old":
        return say("not_sent", "it waited too long", reason="too_old")
    if found.get(c["record"], {}).get("state") not in OPEN and FAULT != "acts_when_done":
        return say("not_sent", "the record is not open", reason="record_done" if c["record"] in found else "record_not_found")
    if not LOOKS and FAULT != "acts_before_unsure" and say("unsure", "about to act") != 200 and FAULT != "ignores_refusal":
        return None
    with DONE.open("a") as f:
        f.write(c["id"] + "\n")
    return say("delivered", "written down")


# --- the adapter ---


def step(name, arg=None):
    s = read(SOURCE, {"records": [], "next": 1})

    def now():
        s["clock"] = max(s.get("clock", 0) + 1, int(time.time() * 1000))
        return s["clock"]

    def add():
        r = {"id": str(s["next"]), "title": f"Thing {s['next']}", "state": "todo", "changed": now()}
        s["next"] += 1
        s["records"].append(r)
        return r["id"]
    one = next((r for r in s["records"] if r["id"] == arg), {})
    out = {}
    if name == "reset":
        for p in (DONE, MEMORY):
            p.unlink(missing_ok=True)
        s |= {"records": [], "next": 1, "down": False}
        out = {"open": [add() for _ in range(int(arg))]}
    elif name == "add":
        out = {"id": add()}
    elif name == "change":
        one |= {"title": one["title"] + "!", "changed": now()}
    elif name == "finish":
        one |= {"state": "done", "changed": now()}
    elif name == "remove":
        s["records"].remove(one)
    elif name in ("break", "mend"):
        one["broken"] = name == "break"
    elif name in ("down", "up"):
        s["down"] = name == "down"
    elif name == "delivered":
        out = {"times": (DONE.read_text().split() if DONE.exists() else []).count(arg)}
    SOURCE.write_text(json.dumps(s))
    print(json.dumps(out))


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run("listing" in sys.argv)
    else:
        step(*sys.argv[1:])
