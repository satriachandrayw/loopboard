"""Dry run of auto-filing on a copy of live rows (docs/design-auto-filing.md). Nothing is written anywhere
but an in-memory database.

  cd worker && uv run --python 3.13 python scripts/auto_filing_dry_run.py <dump-dir> [--samples 20]
      [--item <source:external_id>]... [--task <KEY>]... [--json out.json]

<dump-dir> holds live-<table>.json files (a list of row dicts per table) for projects, epics, tasks and
items, made read-only with
  wrangler d1 execute <db> --remote --json --command "select * from <table>"  ->  [0]['results']
Rows are loaded on the schema before 0008, then every later migration is applied, and the run is
executed in mode `auto` against that copy. The report counts what would be filed and suggested, lists
sample auto-filings with their scores, and shows where each --item / --task ends up.
"""
import argparse
import asyncio
import glob
import json
import os
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "src"), os.path.join(HERE, "..")]
from loopboard import autofile, issue_links  # noqa: E402
from loopboard.db import Repo  # noqa: E402
from tests.fakes.d1 import FakeD1  # noqa: E402

TABLES = ("projects", "epics", "tasks", "items")
BEFORE = "0008"


def load(dump: str) -> FakeD1:
    db = FakeD1()
    mig = sorted(glob.glob(os.path.join(HERE, "..", "migrations", "*.sql")))
    for m in mig:
        if os.path.basename(m) < BEFORE:
            db._conn.executescript(open(m).read())
    db._conn.execute("pragma foreign_keys = off")
    for t in TABLES:
        cols_live = [r[1] for r in db._conn.execute(f"pragma table_info({t})")]
        for r in json.load(open(os.path.join(dump, f"live-{t}.json"))):
            cols = [c for c in r if c in cols_live]
            db._conn.execute(f"insert into {t}({','.join(cols)}) values ({','.join('?' * len(cols))})",
                             [r[c] for c in cols])
    db._conn.commit()
    for m in mig:
        if os.path.basename(m) >= BEFORE:
            db._conn.executescript(open(m).read())
    return db


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--samples", type=int, default=20)
    ap.add_argument("--item", action="append", default=[])
    ap.add_argument("--task", action="append", default=[])
    ap.add_argument("--json")
    ap.add_argument("--now", type=int, default=int(time.time()))
    a = ap.parse_args()
    db = load(a.dump)
    repo = Repo(db)
    q = lambda sql, args=(): [dict(r) for r in db._conn.execute(sql, args)]  # noqa: E731
    keys = {p["id"]: p["key"] for p in q("select id, key from projects")}
    before = {
        "unfiled_items": q("select count(*) n from items where filing = 'unfiled' and status_category != 'canceled' "
                           "and source != 'hermes-asks' and project_id is not null")[0]["n"],
        "epicless_open_tasks": None,
    }
    tasks = q(autofile.TASKS_SQL)
    items = q(autofile.ITEMS_SQL)
    epics = q(autofile.EPICS_SQL)
    t0 = time.time()
    p = autofile.plan(tasks, items, epics, [], mode="auto", max_auto=10 ** 6,
                      waiting=issue_links.waiting_items(items, now=a.now),
                      texts={r["id"]: r["body"] for r in q(autofile.TEXTS_SQL)},
                      old_keys={r["old_key"]: r["subject_id"] for r in q(autofile.OLD_KEYS_SQL)})
    plan_seconds = round(time.time() - t0, 2)
    from loopboard.autofile_match import task_candidate, linked_items
    links = linked_items(items)
    before["epicless_open_tasks"] = sum(1 for t in tasks if task_candidate(t, links.get(t["id"], [])))
    task_by_id = {t["id"]: t for t in tasks}
    item_by_id = {i["id"]: i for i in items}
    epic_by_id = {e["id"]: e for e in epics}
    autos_i = [x for x in p.autos if x.subject_type == "item"]
    autos_t = [x for x in p.autos if x.subject_type == "task"]
    report = {
        "plan_seconds": plan_seconds,
        "considered": before,
        "auto": {"items": len(autos_i), "tasks": len(autos_t),
                 "items_by_project": dict(Counter(keys[task_by_id[x.target_id]["project_id"]] for x in autos_i)),
                 "items_open": sum(1 for x in autos_i if autofile._visible(item_by_id[x.subject_id])),
                 "items_by_source": dict(Counter(item_by_id[x.subject_id]["source"] for x in autos_i))},
        "suggested": {"items": len({k[1] for k in p.open_rows if k[0] == "item"}),
                      "tasks": len({k[1] for k in p.open_rows if k[0] == "task"}),
                      "items_with_a_match_not_shown": sum(
                          1 for iid in p.item_matches if not autofile._visible(item_by_id[iid])
                          and iid not in {x.subject_id for x in autos_i})},
        "samples": [],
        "tasks_filed": [],
        "checks": {},
    }
    ranked = sorted(autos_i, key=lambda x: (-x.match.score, x.subject_id))
    step = max(1, len(ranked) // a.samples) if ranked else 1
    for x in ranked[::step][:a.samples]:
        it, t = item_by_id[x.subject_id], task_by_id[x.target_id]
        report["samples"].append({"item": f"{it['source']}:{it['external_id']}", "title": it["title"][:90],
                                  "task": t["key"], "summary": t["summary"][:90], "score": x.match.score,
                                  "reasons": x.match.reasons[:2]})
    for x in autos_t:
        t, e = task_by_id[x.subject_id], epic_by_id[x.target_id]
        report["tasks_filed"].append({"task": t["key"], "summary": t["summary"][:90], "epic": e["key"],
                                      "epic_title": e["title"][:60], "score": x.match.score,
                                      "reasons": x.match.reasons[:2]})

    # Apply on the copy (no cap) and read where the asked subjects end up.
    import loopboard.autofile as af
    af.MAX_AUTO = 10 ** 6
    out = await autofile.run(repo, now=a.now, mode="auto")
    report["applied_on_copy"] = out
    for ref in a.item:
        src, ext = ref.split(":", 1)
        r = q("select i.filing, t.key task, e.key epic from items i left join tasks t on t.id = i.task_id "
              "left join epics e on e.id = i.epic_id where i.source = ? and i.external_id = ?", (src, ext))
        m = p.item_matches.get(next((i["id"] for i in items if i["source"] == src and i["external_id"] == ext), -1))
        report["checks"][ref] = {**(r[0] if r else {"missing": True}),
                                 "matches": [(task_by_id[x.target_id]["key"], x.score, x.sure) for x in m or []]}
    for key in a.task:
        r = q("select t.key, e.key epic from tasks t left join epics e on e.id = t.epic_id where t.key = ?", (key,))
        tid = next((t["id"] for t in tasks if t["key"] == key), -1)
        m = p.task_matches.get(tid)
        report["checks"][key] = {**(r[0] if r else {"missing": True}),
                                 "matches": [(epic_by_id[x.target_id]["key"], x.score, x.sure) for x in m or []]}
    if a.json:
        json.dump(report, open(a.json, "w"), indent=1)
    print(json.dumps({k: v for k, v in report.items() if k not in ("samples", "tasks_filed")}, indent=1))
    print("samples:")
    for s in report["samples"]:
        print(f"  {s['score']:.2f}  {s['item']}  ->  {s['task']}   | {s['title'][:60]}")
    print("tasks filed:")
    for s in report["tasks_filed"]:
        print(f"  {s['score']:.2f}  {s['task']} -> {s['epic']}   | {s['summary'][:60]}")


if __name__ == "__main__":
    asyncio.run(main())
