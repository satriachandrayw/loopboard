"""Runs a new connector beside the old script for some days, and says whether both give the same board.

    python compare.py tick  --settings wiki.toml     one comparison; start it every 15 minutes
    python compare.py now   --settings wiki.toml     what the last comparison found, record by record
    python compare.py prove --settings wiki.toml     plant one difference of each sort, and see that each is found

Nothing it sends leaves this computer, so it cannot change the live board. Each time it
1. copies the source's input once, so that both sides read the same;
2. lets the old script send it to a private board, and the connector to a private gateway with a private board behind it.
   Both boards and the gateway run the real code (boards.py), and are kept from one time to the next;
3. compares the two boards, record by record. Every difference gets its cause, or counts as not explained;
4. reads the live board, to be sure that the private old one shows the same as the board people look at.
`tick` prints nothing, except one line when a day is over. After the last day it does nothing any more."""
import argparse
import importlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import datetime
from pathlib import Path

import shown
from shown import Difference

DAY = 86400
ENOUGH = 0.9  # of the comparisons of a day
PROJECTS = "select id, key, name, created_at from projects"
TIMEOUT = 300  # seconds for one side; `timeout` in the settings says another


class NoComparison(Exception):
    """This time nothing could be compared, and why."""


def _run(argv: list[str], env: dict, say: str, timeout: int = TIMEOUT) -> str:
    clean = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR") if k in os.environ}
    try:
        r = subprocess.run(argv, env=clean | env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NoComparison(f"{say} did not run: {type(e).__name__}") from None
    if r.returncode not in (0, 1, 2, 3):  # those say a failed run, and its report tells more
        raise NoComparison(f"{say} stopped with exit code {r.returncode}: {(r.stderr or r.stdout).strip()[-200:]}")
    return r.stdout


def live_rows(s: dict, name: str, sql: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as out:
        for n in range(3):
            r = subprocess.run([Path(a).expanduser() if a.startswith("~") else a.format(name=name, sql=sql, out=out) for a in s["live"]],
                               capture_output=True, text=True, timeout=TIMEOUT)
            f = Path(out) / f"{name}.json"
            if r.returncode == 0 and f.exists():
                return json.loads(f.read_text())
            time.sleep(5 * n)
    raise NoComparison(f"the live board could not be read: {(r.stdout + r.stderr).strip()[-200:]}")


def explain(found: list[Difference], skipped: dict, held: set[str], known: list[dict]) -> list[Difference]:
    for d in found:
        why = next((k["why"] for k in known if k["record"] == d.record and k.get("field", d.field) == d.field), None)
        if d.cause is None:
            d.cause = why or (f"the connector left it out and the board keeps what it had: {skipped[d.record]}" if d.record in skipped else
                              "too many records went at once, so the gateway keeps them until a person agrees" if d.record in held else None)
    return found


def compare(s: dict, state: Path, now: float) -> dict:
    import boards  # here: `now` and the day's line need none of it
    case = importlib.import_module(f"cases.{s['source']}")
    connector, mine, patience = Path(s["connector"]).expanduser(), s[s["source"]] | {"state": str(state)}, s.get("timeout", TIMEOUT)
    declared = json.loads((connector / "connector.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "input"
        folder.mkdir()
        frozen_at = time.time()
        case.freeze(mine, folder)
        live = shown.read(live_rows(s, "board", shown.sql(s["source"])))
        projects = live_rows(s, "projects", PROJECTS)
        seed = case.seed(lambda name, sql: live_rows(s, name, sql)) if hasattr(case, "seed") and not all(boards.started(state / f"{x}-board.db") for x in ("old", "new")) else None
        for f in [*state.glob("*.db*"), *state.glob("*.json")] if seed is not None else ():
            f.unlink()  # left by a first comparison that was stopped halfway: both sides begin again, together
        a = boards.Board(state / "old-board.db", s["source"], projects, seed)
        b = boards.Board(state / "new-board.db", s["source"], projects, seed)
        gate = boards.Gateway(state / "gateway.db", b, declared)
        try:
            before = b.shown()
            argv, env = case.old(mine, folder, a.server.url, a.key)
            said = _run(argv, env, "the old script", patience)
            _run(["python3", "-I", str(connector), *case.new(mine, folder)], {"LOOPBOARD_ADDRESS": gate.server.url, "LOOPBOARD_KEY": gate.key}, "the connector", patience)
            wrong = gate.settle()
            old, new = a.shown(), b.shown()
        finally:
            for x in (a, b, gate):
                x.server.close()
                x.db._conn.close()
            for f in folder.rglob("*"):  # so that a copy nobody may read can be deleted
                if not f.is_symlink() and not os.access(f, os.R_OK):
                    f.chmod(0o700)
    found = shown.diff(old, new)
    for d in found if hasattr(case, "cause") else ():
        d.cause = d.cause or case.cause(d, old["records"].get(d.record), new["records"].get(d.record))
    found = explain(found, {x["id"]: x["reason"] for x in new["run"].get("skipped", [])}, gate.held, s.get("explained", []))
    problems = list(wrong)
    for side, run in (("old script", old["run"]), ("new connector", new["run"])):
        if (run.get("last_heard_at") or 0) < int(frozen_at):
            problems.append(f"the {side} sent no report")
        elif run["outcome"] == "failed" and not (side == "old script" and getattr(case, "GOOD_LEG", "\0") in said):
            problems.append(f"the {side} failed: {run['reason']}")
    return {"records": len(new["records"]), "problems": problems, "differences": [d.as_dict() for d in found],
            "live": [d.as_dict() for d in _against_live(old, live, state, frozen_at, case)], "skipped": new["run"].get("skipped", []),
            "changed": sorted({d.record for d in shown.diff(before, new)}) if before["run"] else []}


def _against_live(old: dict, live: dict, state: Path, frozen_at: float, case=None) -> list[Difference]:
    """The private old board against the live one. The live one is up to one run behind, so a difference counts only when it is
    still the same although the old script has run on the live board since it was first seen."""
    seen_file = state / "behind.json"
    seen = json.loads(seen_file.read_text()) if seen_file.exists() else {}
    found, keep = shown.diff(live, old), {}
    if hasattr(case, "live_counts"):  # what other sources and people do on the live board is not on the private one
        found = [d for d in found if case.live_counts(d, old["records"].get(d.record))]
    ran = live["run"].get("last_good_at") or 0
    for d in found:
        k = f"{d.record}|{d.field}|{d.new}"
        keep[k] = seen.get(k, frozen_at)
        if d.cause is None and ran <= keep[k]:
            d.cause = "changed since the old script's last run on the live board"
        elif d.cause is None and k not in seen:
            d.cause = "the old script ran on the live board during this comparison"
    seen_file.write_text(json.dumps(keep))
    return found


# --- what it says ---

def unexplained(e: dict, known: list[dict]) -> list[str]:
    told = {(k["record"], k.get("field")) for k in known}
    out = list(e.get("problems", ()))
    for side in ("differences", "live"):
        out += [("the live board differs: " if side == "live" else "") + Difference(**d).words() for d in e.get(side, ())
                if d["cause"] is None and (d["record"], d["field"]) not in told and (d["record"], None) not in told]
    return out


def day_line(entries: list[dict], day: int, s: dict) -> tuple[bool, str]:
    """(whether the day counts, its one line)."""
    head, want = f"{s['label']}, day {day} of {s['days']}", round(DAY / 60 / s["every_minutes"])
    done = [e for e in entries if "no_comparison" not in e]
    look = list(dict.fromkeys(x for e in done for x in unexplained(e, s.get("explained", []))))
    if look:
        return False, f"{head}: LOOK. {look[0]}." + (f" And {len(look) - 1} more." if len(look) > 1 else "") + " Old and new differ and nobody knows why yet."
    if len(done) < want * ENOUGH:
        why = next((e["no_comparison"] for e in reversed(entries) if "no_comparison" in e), "the job did not start")
        return False, f"{head}: NOT ENOUGH. Only {len(done)} of {want} comparisons ran. Last reason: {why}."
    edits = sorted({r for e in done for r in e["changed"]})
    explained = len({(d["record"], d["field"]) for e in done for d in e["differences"]})
    return True, (f"{head}: GOOD. Old and new gave the same {done[-1]['records']} records in all {len(done)} comparisons. "
                  + (f"Changed on the way and followed: {', '.join(edits)}." if edits else "Nothing changed at the source, so no change was tested.")
                  + (f" {explained} known differences, each with its cause." if explained else ""))


def _log(state: Path) -> list[dict]:
    f = state / "log.jsonl"
    return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


def tick(s: dict, now: float) -> str | None:
    state = Path(s["state"]).expanduser()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    entries, told = _log(state), (state / "days.txt")
    said = told.read_text().splitlines() if told.exists() else []
    if len(said) >= s["days"]:
        return None
    try:
        entry = compare(s, state, now)
    except NoComparison as e:
        entry = {"no_comparison": str(e)}
    except Exception as e:  # noqa: BLE001 - a day must not end without a word because one comparison broke
        entry = {"no_comparison": f"{type(e).__name__}: {e}"[:300]}
    entry["at"] = round(now)
    with (state / "log.jsonl").open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    entries.append(entry)
    start, day = entries[0]["at"], len(said) + 1
    if now < start + day * DAY:
        return None
    ok, line = day_line([e for e in entries if start + (day - 1) * DAY <= e["at"] < start + day * DAY], day, s)
    said.append(("ok   " if ok else "look ") + line)
    told.write_text("\n".join(said) + "\n")
    if day == s["days"]:
        line += " All days were good: ready for the switch." if all(x.startswith("ok") for x in said) else " Not ready for the switch: one of the days was not good."
    return line


def words(s: dict) -> str:
    """The last comparison, for a person."""
    state = Path(s["state"]).expanduser()
    entries = _log(state)
    if not entries:
        return "Nothing was compared yet."
    e = entries[-1]
    out = [f"{s['label']}, compared at {datetime.fromtimestamp(e['at']):%d %b %H:%M}. {len(entries)} comparisons so far."]
    if "no_comparison" in e:
        return "\n".join([*out, f"This one could not be made: {e['no_comparison']}"])
    look = unexplained(e, s.get("explained", []))
    out.append(f"{e['records']} records. " + (f"Not explained: {len(look)}." if look else "No difference without a cause."))
    for title, rows in (("Old script against new connector", e["differences"]), ("Live board against old script here", e["live"])):
        out.append(f"\n{title}: " + ("the same: records, status, who it waits on, task, links and texts." if not rows else f"{len(rows)} differences."))
        for d in rows:
            out += [f"- {Difference(**d).words()} ({d['sort']})", f"    old: {d['old']}", f"    new: {d['new']}", f"    cause: {d['cause'] or 'NOT KNOWN YET'}"]
    out += [f"- {p}" for p in e["problems"]]
    return "\n".join(out)


# --- does it notice? ---

# A made-up piece of work on both boards, because notes have no status, waiter or task. Then one change on the new board only.
MADE_UP = """insert into tasks(id, project_id, seq, key, type, summary, description, done_when, owner, reporter, status, created_at, updated_at, last_activity_at) select 900001 + value, (select min(id) from projects),
 900001 + value, 'MADEUP-' || (1 + value), 'task', 'Made up', '', '', 'compare', 'compare', 'todo', 1, 1, 1 from json_each('[0, 1]');
insert into items(id, source, external_id, project_id, filing, title, url, status_category, waiting_on, last_activity_at, created_at, updated_at, task_id, beat_at)
 select 900001 + value, '{s}', 'made-up-' || (1 + value), (select min(id) from projects), 'standalone', 'Made up', 'https://made.example/1', 'todo', 'agent:helper', 1, 1, 1, 900001, 9999
 from json_each('[0, 1]');
insert into progress(item_id, ref, at, by, kind, text, created_at) values (900001, 'e1', 1, 'Helper', 'comment', 'One.', 1), (900001, 'e2', 2, 'Helper', 'comment', 'Two.', 1)"""
PLANTS = [
    ("record", "a record that did not arrive", "delete from items where external_id = 'made-up-2'"),
    ("record", "a record too many", "insert into items(source, external_id, filing, title, status_category, last_activity_at, created_at, updated_at) "
                                    "values ('{s}', 'made-up-3', 'unfiled', 'Made up', 'todo', 1, 1, 1)"),
    ("status", "another status", "update items set status_category = 'done' where external_id = 'made-up-1'"),
    ("who it waits on", "another one it waits on", "update items set waiting_on = 'human:owner' where external_id = 'made-up-1'"),
    ("task", "another task", "update items set task_id = 900002 where external_id = 'made-up-1'"),
    ("link", "another page", "update items set url = 'https://made.example/2' where external_id = 'made-up-1'"),
    ("text", "another title", "update items set title = 'Made up!' where external_id = 'made-up-1'"),
    ("text", "a line of history that is missing", "delete from progress where item_id = 900001 and ref = 'e1'"),
    ("text", "another last line", "update progress set text = 'Made up!' where item_id = 900001 and ref = 'e2'"),
    ("status", "no sign of life for an hour", "update items set beat_at = beat_at - 3600 where external_id = 'made-up-1'"),
    ("status", "an agent that rests", "update items set beat_idle = 1 where external_id = 'made-up-1'"),
    ("status", "another time of its last activity", "update items set last_activity_at = 2 where external_id = 'made-up-1'"),
    ("record", "a project without its notes", "delete from project_contexts where project_id = {p}"),
    ("text", "one word of a summary", "update project_contexts set summary = summary || '.' where project_id = {p}"),
    ("text", "the words of a topic", "update project_contexts set topics = json_set(topics, '$[0].line', 'other') where project_id = {p}"),
    ("link", "the page of a topic", "update project_contexts set topics = json_set(topics, '$[0].path', 'topics/Other.md') where project_id = {p}"),
    ("text", "a topic that is missing", "update project_contexts set topics = json_remove(topics, '$[0]') where project_id = {p}"),
    ("link", "the page of the project", "update project_contexts set hub_path = 'projects/Other.md' where project_id = {p}")]


def prove(s: dict) -> list[tuple[bool, str]]:
    """[(found, what was planted)], on copies of the two private boards."""
    state, out = Path(s["state"]).expanduser(), []
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("old-board.db", "new-board.db"):
            with sqlite3.connect(state / name) as a, sqlite3.connect(Path(tmp) / name) as b:
                a.backup(b)
                b.executescript(MADE_UP.format(s=s["source"]))

        def board(name: str, change: str = "") -> dict:
            db = sqlite3.connect(":memory:")
            with sqlite3.connect(Path(tmp) / name) as a:
                a.backup(db)
            db.row_factory = sqlite3.Row
            if change:
                n = db.execute(change).rowcount
                assert n == 1, f"the plant changed {n} rows"
            return shown.read([dict(r) for r in db.execute(shown.sql(s["source"]))])
        with sqlite3.connect(Path(tmp) / "new-board.db") as db:
            p = db.execute("select max(project_id) from project_contexts where json_array_length(topics) > 0").fetchone()[0]
        old = board("old-board.db")
        same = {(d.record, d.field) for d in shown.diff(old, board("new-board.db"))}
        for sort, what, change in PLANTS:
            if p is None and "{p}" in change:
                continue
            fresh = [d for d in shown.diff(old, board("new-board.db", change.format(s=s["source"], p=p))) if (d.record, d.field) not in same]
            out.append((any(d.sort == sort and d.cause is None for d in fresh), f"{what} ({sort})"))
    return out


def load(path: Path) -> dict:
    s = tomllib.loads(path.expanduser().read_text(encoding="utf-8"))
    if not re.fullmatch(shown.NAME, s["source"]):
        raise SystemExit("source is not a source name")
    return {"label": s["source"].capitalize(), "days": 3, "every_minutes": 15, **s}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("tick", "now", "prove"))
    ap.add_argument("--settings", type=Path, required=True)
    a = ap.parse_args(argv)
    s = load(a.settings)
    if a.what == "tick":
        if line := tick(s, time.time()):
            print(line)
        return 0
    if a.what == "now":
        print(words(s))
        return 0
    got = prove(s)
    print("\n".join(f"{'found ' if ok else 'MISSED'} {what}" for ok, what in got))
    print(f"{sum(ok for ok, _ in got)} of {len(got)} planted differences were found.")
    return not all(ok for ok, _ in got)


if __name__ == "__main__":
    sys.exit(main())
