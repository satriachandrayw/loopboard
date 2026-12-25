"""Adapter for the contract kit: keeps the desk's test source and starts desk.py.

The kit runs `python3 adapter.py <step> [argument]` in the folder it was started
from. Every step gets KIT_DIR, an empty folder for the check; the test source and
the desk's book live there. Steps that print a result print one JSON object.
"""

import datetime as dt
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ["KIT_DIR"]
SOURCE = os.path.join(KIT, "desk.json")  # the desk's export
DOWN = SOURCE + ".down"                  # while the desk is "down", its export is moved here
BOOK = os.path.join(KIT, "desk-book.txt")  # the desk's message book, one line per note


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def load():
    with open(SOURCE, encoding="utf-8") as f:
        return json.load(f)


def save(data):
    tmp = SOURCE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, SOURCE)


def new_request(n):
    return {
        "id": str(n),
        "title": f"Book request {n}",
        "state": "new",
        "assignee": "staff",
        "text": "A patron asked for a book. The edition is not chosen yet.",
        "url": f"https://desk.example/requests/{n}",
        "last_activity_at": iso(now()),
        "revision": 0,
    }


def touch(rec):
    """Move last_activity_at forward by at least a second, so every change has a higher version."""
    earlier = parse_time(rec["last_activity_at"]) + dt.timedelta(seconds=1)
    rec["last_activity_at"] = iso(max(now(), earlier))


def find(data, rid):
    for rec in data["requests"]:
        if rec["id"] == rid:
            return rec
    raise SystemExit(f"no request {rid}")


def delivered(command_id):
    """How many times the command reached the desk's book."""
    if not os.path.exists(BOOK):
        return 0
    with open(BOOK, encoding="utf-8") as book:
        return sum(1 for line in book if line.split("\t", 1)[0] == command_id)


def run_connector():
    env = dict(os.environ, DESK_SOURCE=SOURCE, DESK_BOOK=BOOK)
    subprocess.run([sys.executable, os.path.join(HERE, "desk.py")], env=env, cwd=KIT, timeout=170)


def step(name, arg):
    if name == "reset":
        for path in (DOWN, BOOK):
            if os.path.exists(path):
                os.remove(path)
        n = int(arg)
        save({"next_id": n + 1, "requests": [new_request(i) for i in range(1, n + 1)]})
        return {"open": [str(i) for i in range(1, n + 1)]}
    if name == "add":
        data = load()
        n = data["next_id"]
        data["next_id"] = n + 1
        data["requests"].append(new_request(n))
        save(data)
        return {"id": str(n)}
    if name == "down":
        if os.path.exists(SOURCE):
            os.rename(SOURCE, DOWN)
        return None
    if name == "up":
        if os.path.exists(DOWN):
            os.rename(DOWN, SOURCE)
        return None
    if name == "delivered":
        return {"times": delivered(arg)}
    if name == "run":  # "run listing" is the same run: the connector lists in every run
        run_connector()
        return None

    data = load()
    rec = find(data, arg)
    if name == "change":
        rec["revision"] += 1
        rec["title"] = f"Book request {arg}, revision {rec['revision']}"
        touch(rec)
    elif name == "finish":
        rec["state"] = "done"
        touch(rec)
    elif name == "remove":
        data["requests"].remove(rec)
    elif name == "break":  # leave out the title, which the connector needs
        if "title" in rec:
            rec["title_hidden"] = rec.pop("title")
    elif name == "mend":
        if "title_hidden" in rec:
            rec["title"] = rec.pop("title_hidden")
    else:
        raise SystemExit(f"unknown step {name}")
    save(data)
    return None


if __name__ == "__main__":
    result = step(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    if result is not None:
        print(json.dumps(result))
