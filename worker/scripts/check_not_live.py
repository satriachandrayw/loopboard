"""Does the board list exactly what GitHub says is not live? Per repo, pull request by pull request (GitHub issue #119).

  cd worker && uv run --python 3.13 python scripts/check_not_live.py COPY.db GITHUB.json

COPY.db is an SQLite copy of the board, opened read-only (`wrangler d1 export <db> --remote --output copy.sql`, then
`sqlite3 copy.db < copy.sql`), made after a run of the GitHub connector with `not_live = true`. The script asks it through the code of
the page itself. Nothing goes out.

GITHUB.json has one entry per repo, in one of two shapes:

  {"owner/app": [{"number": 7, "state": "OPEN"}, {"number": 5, "state": "MERGED"}]}
      the pull requests that are not live, already picked: the open ones, and those merged into development and not on main.

  {"owner/app": {"ahead": ["<sha>", ...], "pulls": [...]}}
      as GitHub gives them, and the script picks: `ahead` has the commits development has and main lacks (`gh api --paginate
      'repos/OWNER/APP/compare/main...development?per_page=250' --jq '.commits[].sha'`, one per line; empty without a development
      branch) and `pulls` is `gh pr list -R OWNER/APP --state all --limit 2000 --json number,title,state,isDraft,mergeCommit`.

It prints each difference on its own line, and per repo how many agree. Exit 0 when there is none, 1 with differences, 2 when a file
cannot be used."""
import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from loopboard import not_live  # noqa: E402
from named_pairs import CopyRepo  # noqa: E402


def expected(entry) -> dict[int, dict]:
    """What GitHub says is not live: number -> {open, draft (None: not said), title}."""
    pulls, ahead = (entry, None) if isinstance(entry, list) else (entry["pulls"], set(entry["ahead"]))
    out = {}
    for p in pulls:
        state = str(p["state"]).upper()
        if state == "OPEN" or state == "MERGED" and (ahead is None or (p.get("mergeCommit") or {}).get("oid") in ahead):
            out[int(p["number"])] = {"open": state == "OPEN", "draft": p.get("isDraft"), "title": p.get("title") or ""}
    return out


async def on_board(repo) -> tuple[dict[str, dict[int, dict]], bool]:
    """repo -> number -> {open, draft, title, group}, as the page lists them. One merged into a branch nothing carries on is on the
    page, but not on development: it is left out here."""
    got = await not_live.view(repo)
    out: dict[str, dict[int, dict]] = {}
    for p in got["projects"]:
        for r in p["repos"]:
            groups = {"release pull request": r["releases"], "in the open release": [m for x in r["releases"] for m in x["merged"]],
                      "waiting": r["merged"], "open": r["open"], "counted apart": r["apart"]}
            mine = out.setdefault(r["repo"], {})
            for group, rows in groups.items():
                for x in rows:
                    if x.get("why") != "elsewhere":
                        mine[int(x["number"].lstrip("#"))] = {"open": x["state"] != "merged", "draft": x["state"] == "draft", "held": x["state"] == "on_hold",
                                                              "title": x["title"], "group": group, "project": p["key"]}
    return out, got["tracked"]


def words(x: dict) -> str:
    return "open" if x["open"] else "merged, not live"


def differences(want: dict[int, dict], have: dict[int, dict]) -> list[str]:
    out = []
    for n in sorted(want.keys() | have.keys()):
        w, h = want.get(n), have.get(n)
        if h is None:
            out.append(f"#{n} is missing on the board: GitHub says {words(w)}. {w['title']}")
        elif w is None:
            out.append(f"#{n} is on the board ({h['group']}, project {h['project']}), but GitHub does not have it as not live. {h['title']}")
        elif w["open"] != h["open"]:
            out.append(f"#{n}: GitHub says {words(w)}, the board says {words(h)}. {h['title']}")
        elif w["open"] and w["draft"] is not None and w["draft"] != h["draft"] and not h["held"]:
            out.append(f"#{n}: GitHub says {'draft' if w['draft'] else 'not a draft'}, the board says otherwise. {h['title']}")
    return out


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("copy")
    ap.add_argument("github")
    a = ap.parse_args(argv)
    try:
        want = {name: expected(entry) for name, entry in json.loads(Path(a.github).read_text()).items()}
        have, tracked = await on_board(CopyRepo(a.copy))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as e:
        print(f"cannot use these files: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if not tracked:
        print("NOTE  no pull request on this copy says how it stands to its release: the connector has not run with `not_live = true` yet")
    found = 0
    for name in sorted(want.keys() | have.keys()):
        if name not in want:
            print(f"NOTE  {name}: on the board, not in {a.github}, so not checked")
            continue
        mine = have.get(name, {})
        diff = differences(want[name], mine)
        found += len(diff)
        merged, apart = (sum(1 for x in mine.values() if not x["open"] and (x["group"] == "counted apart") is y) for y in (False, True))
        print(f"{'DIFF' if diff else 'OK'}  {name}: GitHub {len(want[name])}, board {len(mine)} "
              f"({sum(x['open'] for x in mine.values())} open, {merged} merged, {apart} merged and counted apart)")
        for d in diff:
            print(f"      {d}")
    print(f"{found} {'difference' if found == 1 else 'differences'}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
