"""Every pair the rule of loopboard#110 joins, on a copy of the live board, to be read by hand before the release.

  cd worker && uv run --python 3.13 python scripts/named_pairs.py COPY.db [--now EPOCH] [--days 14] [--json OUT.json]

COPY.db is an SQLite file with the board's tables, such as `wrangler d1 export <db> --remote --output copy.sql` followed by
`sqlite3 copy.db < copy.sql`. It is opened read-only: nothing is written to it and nothing goes out. The script prints each pair the
rule JOINS (the pull request's title, the issue, both tasks and which one stays), then each pair it only SUGGESTS and why, then what
the hold rule takes out of Needs you. Read the first list line by line: the release waits until none of it is wrong.

A merge done earlier is not listed: the two are on one task by then. --now sets the time the copy was made (default: now), so that an
old copy still has its merged pull requests of the last 14 days. Exit 0 also with nothing to join; 2 when the file is no copy of the board.
"""
import argparse
import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from loopboard import derive, kinds, named_issues, reads  # noqa: E402


class CopyRepo:
    """The reads of loopboard.db.Repo on a file opened read-only; a write fails."""

    def __init__(self, path: str):
        self.con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        self.con.row_factory = sqlite3.Row

    async def query(self, sql, args=()):
        return [dict(r) for r in self.con.execute(sql, tuple(args))]

    async def first(self, sql, args=()):
        return next(iter(await self.query(sql, args)), None)


def line(p) -> dict:
    mine = {"title": p.change["title"], "pull_request": p.change["external_id"], "issue": p.issue["external_id"], "issue_title": p.issue_title,
            "stays": f"{p.into['key']} ({p.into['epic_key'] or 'no epic'}, {p.into['status']}): {p.into['summary']}",
            "goes_in": f"{p.gone['key']} ({p.gone['epic_key'] or 'no epic'}, {p.gone['status']}): {p.gone['summary']}" if p.gone else "the pull request, unfiled"}
    return {**mine, **({"why_not": p.why_not} if p.why_not else {})}


async def held(repo) -> list[dict]:
    rows = [r for r in await reads.load_tasks(repo, open_only=True, with_parked=False) if derive.held(r["items"])]
    return [{"task": f"{r['task']['key']}: {r['task']['summary']}", "on_hold": [i["external_id"] for i in r["items"] if derive.on_hold(i)],
             "still_asks": [a["text"] for a in r["derived"].asks]} for r in rows]


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("copy")
    ap.add_argument("--now", type=int, default=int(time.time()))
    ap.add_argument("--days", type=int, default=named_issues.WINDOW // 86400, help="how long ago a merged pull request may have moved")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    try:
        repo = CopyRepo(a.copy)
        named_issues.WINDOW = a.days * 86400
        p = await named_issues.plan(repo, now=a.now)
        titles = {i["external_id"]: i["title"] for i in await repo.query(
            "select external_id, title from items where source || ':' || external_id in (select value from json_each(?))",
            (json.dumps(kinds.refs_by_key({x.issue["external_id"] for x in (*p.joins, *p.suggests)})),))}
        for x in (*p.joins, *p.suggests):
            x.issue_title = titles.get(x.issue["external_id"])
        out = {"joins": [line(x) for x in p.joins], "suggests": [line(x) for x in p.suggests], "on_hold": await held(repo)}
        n = (await repo.first(f"select count(*) as n from items i where {kinds.sql_is('i', 'change')} and i.filing != 'ignored' "
                              "and i.status_category not in ('done', 'canceled') and i.merged_at is null"))["n"]
    except (sqlite3.Error, OSError) as e:
        print(f"not a copy of the board this rule can read: {e}", file=sys.stderr)
        return 2
    print(f"{n} open pull requests. The rule joins {len(out['joins'])} pairs and suggests {len(out['suggests'])}.")
    for name, words in (("joins", "JOINS"), ("suggests", "SUGGESTS")):
        for k, x in enumerate(out[name], 1):
            print(f"\n{words} {k}: {x['pull_request']}  {x['title']}\n   issue    {x['issue']}  {x['issue_title']}\n   stays    {x['stays']}\n   goes in  {x['goes_in']}"
                  + (f"\n   why not  {x['why_not']}" if "why_not" in x else ""))
    for x in out["on_hold"]:
        print(f"\nON HOLD {x['task']}\n   label on {', '.join(x['on_hold'])}; still asks: {'; '.join(x['still_asks']) or 'nothing'}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
