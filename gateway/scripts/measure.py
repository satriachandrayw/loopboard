"""How many rows a day of traffic writes in the gateway's database, as D1 bills them (`rows_written`).

    uv run --python 3.13 python scripts/measure.py profile.json

It replays a whole day on the real local Workers: each run of each source sends its changes, once an hour a listing, and its
report. Then it moves 31 days on and counts the cleaning up too. The profile holds, per source:
{"every_minutes": 5, "open": 80, "changes": 300, "signs_of_life": 2000, "bytes": 400}, the last three per day and per record.
Changes are spread evenly over the day. That is the dearest way: many in one request share some of the writes."""
import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from acceptance import BOARD, GATE, Local, script

DAY = 1440
DECLARATION = {"contract": 1, "every_minutes": 15, "commands": []}


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def ask(path: str, body=None, key=None) -> tuple[dict, int]:
    req = urllib.request.Request(GATE + path, method="POST", data=json.dumps(body or {}).encode(), headers={
        "User-Agent": "loopboard-measure/1", "Content-Type": "application/json", "X-Kit-Later": "1", **({"Authorization": f"Bearer {key}"} if key else {})})
    for n in range(6):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read()), int(r.headers["X-Rows-Written"])
        except urllib.error.HTTPError as e:  # wrangler dev loads a Worker again when a file beside it changes
            if e.code != 500 or n == 5:
                raise
            time.sleep(5)
    raise AssertionError


class Source:
    def __init__(self, name: str, p: dict, key: str):
        self.name, self.p, self.key, self.n = name, p, key, 0
        self.version = dict.fromkeys(range(max(1, p["open"])), 0)

    def message(self, kind: str, **part) -> dict:
        self.n += 1
        return {"contract": 1, "id": f"{self.name[:20]}-{self.n}", "type": kind, **part}

    def changed(self, i: int) -> dict:
        self.version[i] += 1
        now = time.time()  # the board has no test clock, and refuses a record dated in the future
        return self.message("record.changed", record={
            "id": f"r{i}", "version": self.version[i], "kind": "work", "title": f"Record {i}", "state": "todo", "waits_on": "agent:helper",
            "fingerprint": self.fingerprint(i), "text": "x" * min(self.p["bytes"], 10_000), "last_activity_at": iso(now),
            "sign_of_life": {"at": iso(now)}})

    def fingerprint(self, i: int) -> str:
        return f"{i}-{self.version[i]}"


def replay(sources: list[Source], what: tuple[str, ...]) -> dict:
    """Rows written per source while one day passes. `what`: which of the profile's daily numbers are sent."""
    rows = {s.name: {"messages": 0, "taking in": 0, "passing on": 0} for s in sources}
    ahead, sent = 0, {s.name: 0.0 for s in sources}
    for minute in range(0, DAY, 5):
        now = time.time() + ahead
        for s in sources:
            if minute % s.p["every_minutes"]:
                continue
            due = sum(s.p[w] for w in what) * (minute + s.p["every_minutes"]) / DAY
            count = round(due - sent[s.name])
            sent[s.name] += count
            messages = [s.changed((s.n + k) % len(s.version)) for k in range(count)]
            if "changes" in what and minute % 60 == 0:
                # What this run sends itself comes after the listing, so the listing has it as it was.
                messages.insert(0, s.message("listing", listing={"started_at": iso(now), "complete": False, "records": [
                    {"id": f"r{i}", "fingerprint": s.fingerprint(i)} for i in list(s.version)[:5000]]}))
            if "changes" in what:
                messages.append(s.message("run.report", run={"outcome": "good", "every_minutes": s.p["every_minutes"], "started_at": iso(now)}))
            for at in range(0, len(messages), 100):
                part = messages[at:at + 100]
                _, n = ask("/messages", {"messages": part}, s.key)
                rows[s.name]["taking in"] += n
                rows[s.name]["messages"] += len(part)
            if messages:
                _, n = ask("/kit/pass_on", {"source": s.name})
                rows[s.name]["passing on"] += n
        ask("/kit/clock", {"advance_seconds": 300})
        ahead += 300
    return rows


def main() -> None:
    profile = json.loads(Path(sys.argv[1]).read_text())
    tmp = Path(tempfile.mkdtemp(prefix="gateway-measure-"))
    w = Local(tmp)
    out = {}
    try:
        w.migrate("worker", "loopboard")
        w.migrate("gateway", "loopboard-gateway")
        keys = {}
        for name in profile:
            (tmp / "d.json").write_text(json.dumps({**DECLARATION, "name": name}))
            sql, err = script("gateway", "make_source.py", "--source", name, "--declaration", str(tmp / "d.json"))
            w.sql("gateway", "loopboard-gateway", sql)
            keys[name] = err.split("KEY=", 1)[1].strip()
        w.start("worker")
        w.start("gateway")
        ask("/kit/reset", {"connectors": {}})
        sources = [Source(n, p, keys[n]) for n, p in profile.items()]
        for s in sources:  # the records are there before the day starts; not counted
            for at in range(0, len(s.version), 100):
                ask("/messages", {"messages": [s.changed(i) for i in list(s.version)[at:at + 100]]}, s.key)
            ask("/kit/pass_on", {"source": s.name})
        for label, what in (("changes, listings and reports", ("changes",)), ("signs of life", ("signs_of_life",))):
            rows = replay(sources, what)
            for s in sources:
                r = rows[s.name]
                r["cleaning up"] = r["messages"]  # one row each; checked below
                out.setdefault(s.name, {})[label] = r
        left = w.sql("gateway", "loopboard-gateway", "select count(*) as n, sum(state != 'used') as open from messages")[0]
        if left["open"]:
            print("NOT A NORMAL DAY: some messages were not used, so the numbers below are not right")
        ask("/kit/clock", {"advance_seconds": 32 * 86400})
        got, n = ask("/kit/clean")
        print(f"cleaning up: {left['n']} messages, {n} rows written, {got['removed']} removed; {left['open']} not used")
        size = w.sql("gateway", "loopboard-gateway", "select count(*) as n from records")[0]["n"]
        print(f"records held: {size}; board {BOARD}")
    finally:
        w.close()
    total = {}
    print(f"{'source':<18}{'what':<34}{'messages':>9}{'rows/day':>10}{'rows/month':>12}")
    for name, parts in out.items():
        for label, r in parts.items():
            rows = r["taking in"] + r["passing on"] + r["cleaning up"]
            total[label] = total.get(label, 0) + rows
            print(f"{name:<18}{label:<34}{r['messages']:>9}{rows:>10}{rows * 30:>12,}")
    for label, rows in total.items():
        print(f"{'all':<18}{label:<34}{'':>9}{rows:>10}{rows * 30:>12,}")
    every = sum(total.values()) * 30
    print(f"together {every:,} rows a month: {every / 50_000_000:.1%} of the 50 million included")


if __name__ == "__main__":
    main()
