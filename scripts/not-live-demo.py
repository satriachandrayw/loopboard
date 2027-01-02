#!/usr/bin/env python3
"""What is not live yet, end to end on this machine only (GitHub issue #119): the real GitHub connector reads a made-up GitHub and
sends to the local board, a release happens, it runs again, and each time worker/scripts/check_not_live.py compares a copy of the
board's database with that GitHub. Prints `NOT LIVE PASS` when nothing differs. The board keeps the projects, to look at.

    bash .claude/skills/verify/board.sh start      # after `seed`, see .claude/skills/verify/SKILL.md
    python3 scripts/not-live-demo.py"""
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "connectors" / "src"), str(ROOT / "connectors" / "tests")]
from fake_github import DAY, FakeGitHub  # noqa: E402
from loopboard_connectors import cli  # noqa: E402

URL = "http://localhost:8810"
STATE = ROOT / "worker" / ".wrangler" / "verify"
NOW = int(time.time())
PROJECTS = {"SHOP": "Harbour Shop", "BOOKS": "Bookkeeping", "LAW": "Law Desk", "NEWS": "Newsletter"}
TASKS = {"SHOP": ["Take payment by QR code", "Show the delivery cost before checkout", "Let customers save their address"],
         "BOOKS": ["Import the bank statement", "Send a monthly summary"]}


def api(path, body=None):
    req = urllib.request.Request(URL + path, data=body and json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Cf-Access-Jwt-Assertion": (STATE / "access" / "owner.jwt").read_text().strip()})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def database() -> Path:
    for f in (STATE / "data" / "d1").rglob("*.sqlite"):
        with sqlite3.connect(f) as con:
            if con.execute("select 1 from sqlite_master where name = 'items'").fetchone():
                return f
    raise SystemExit("no local board: run board.sh seed and start first")


def token() -> str:
    """A token for the connector, written straight into the local database."""
    out = subprocess.run(["uv", "run", "--python", "3.13", "python", "scripts/make_token.py", "--name", f"not-live-{NOW}", "--scopes", "ingest",
                          "--source", "github"], cwd=ROOT / "worker", capture_output=True, text=True, check=True).stdout
    with sqlite3.connect(database(), timeout=20) as con:
        con.execute(next(x for x in out.splitlines() if x.lower().startswith("insert")).rstrip(";"))
    return re.search(r"lb_[\w-]{20,}", out)[0]


def shop() -> FakeGitHub:
    gh = FakeGitHub("example/shop", now=NOW)
    done = [(41, 24, "[SHOP-1] Take payment by QR code"), (43, 20, "[SHOP-2] Show the delivery cost before checkout"),
            (44, 19, "Fix the total when a coupon and a gift card are used together"), (47, 12, "[SHOP-3] Let customers save their address"),
            (49, 9, "[BOOKS-1] Send each order to the bank statement import"), (52, 6, "Faster product photos on slow phones"),
            (55, 3, "Say why a card was refused, in the customer's language and with what they can do next"), (56, 1, "Sort sizes from small to large")]
    for n, days, title in done:
        gh.open(n, f"work-{n}", "development", days=days + 2, title=title).merge(n, days=days)
    gh.open(45, "hotfix-45", "main", days=18, title="Stop the double charge").merge(45, days=18)
    gh.branches["sync-46"] = gh.branches["development"]
    gh.commit("sync-46", 17, gh.branches["main"])
    gh.open(46, "sync-46", "development", days=17, title="Bring the double charge fix back into development").merge(46, days=17)
    for n, days, title, files in ((48, 11, "Test the coupon rules", ["tests/test_coupon.py"]), (53, 5, "Describe the release steps", ["docs/release.md"])):
        gh.open(n, f"work-{n}", "development", days=days, title=title).merge(n, days=days)
        gh.prs[n]["files"] = files
    gh.branches["feature/loyalty"] = "root"
    gh.open(42, "work-42", "feature/loyalty", days=11, title="Loyalty points on the receipt").merge(42, days=10)
    for n, days, title, kw in (
            (57, 1, "Remember the last delivery area", {}), (58, 2, "Search by product code", {}), (59, 4, "Refund part of an order", {}),
            (60, 30, "Try a new checkout in one page", {"draft": True}), (61, 8, "Move the shop to the new mail sender", {"labels": ["on-hold"]}),
            (62, 0, "Show stock per store", {})):
        gh.open(n, f"work-{n}", "development", days=days, title=title, **kw)
    gh.running.add(62)
    gh.conflicts = {59}
    return gh


def books() -> FakeGitHub:
    gh = FakeGitHub("example/books", now=NOW)
    for n, days, title in ((11, 9, "[BOOKS-1] Import the bank statement"), (12, 6, "[BOOKS-2] Send a monthly summary"), (13, 4, "Round tax per line, as the tax office does")):
        gh.open(n, f"work-{n}", "development", days=days + 1, title=title).merge(n, days=days)
    return gh.open(14, "development", "main", days=2, title="Release: bank import and monthly summary")


def law() -> FakeGitHub:
    return FakeGitHub("example/law", now=NOW).open(3, "work-3", "development", days=178, title="Ask for consent before the first call").merge(3, days=176)


def news() -> FakeGitHub:
    gh = FakeGitHub("example/news", now=NOW, branches=("main",))
    gh.open(7, "work-7", "main", days=4, title="A shorter welcome mail").merge(7, days=3)
    return gh.open(8, "work-8", "main", days=2, title="Let readers choose the day")


def graphql(gits):
    def ask(query, v):
        gh = gits[f"{v['owner']}/{v['name']}"]
        rows = {f"p{n}": {"mergeable": "CONFLICTING" if n in getattr(gh, "conflicts", ()) else "MERGEABLE",
                          "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}} for n in gh.prs}
        return {"data": {"repository": rows}}
    return ask


def sync(gits, key, folder, now) -> None:
    config = folder / "config.toml"
    names = {"example/shop": "SHOP", "example/books": "BOOKS", "example/law": "LAW", "example/news": "NEWS"}
    config.write_text(f'[loopboard]\nurl = "{URL}"\ntoken_env = "LB"\n[general]\nhuman = "owner"\n[github]\ntoken_env = "GH"\nnot_live = true\n'
                      'change_scope = true\nlabels = true\nfiling_hints = true\n[github.repos]\n' + "".join(f'"{r}" = "{p}"\n' for r, p in names.items())
                      + "[github.live_branches]\n" + "".join(f'"{r}" = ["main"]\n' for r in names))

    def fetch(url):
        return next(gh for repo, gh in gits.items() if f"/repos/{repo}/" in url)(url)
    code = cli.main(["sync", "github", "--config", str(config)], env={"LB": key, "GH": "none"}, fetch_json=fetch, graphql=graphql(gits), now=now)
    if code:
        raise SystemExit(f"the connector failed ({code})")


def check(gits, folder) -> None:
    """GitHub's side straight from the made-up branches, so not through the connector."""
    said = {}
    for repo, gh in gits.items():
        ahead = gh.reach(gh.branches["development"]) - gh.reach(gh.branches["main"]) if "development" in gh.branches else set()
        said[repo] = {"ahead": sorted(ahead), "pulls": [
            {"number": p["number"], "title": p["title"], "state": "MERGED" if p["merged_at"] else p["state"].upper(), "isDraft": p["draft"],
             "mergeCommit": p["merge_commit_sha"] and {"oid": p["merge_commit_sha"]}} for p in gh.prs.values()]}
    (folder / "github.json").write_text(json.dumps(said))
    with sqlite3.connect(database(), timeout=20) as a, sqlite3.connect(folder / "copy.db") as b:
        a.backup(b)
    if subprocess.run(["uv", "run", "--python", "3.13", "python", "scripts/check_not_live.py", str(folder / "copy.db"), str(folder / "github.json")],
                      cwd=ROOT / "worker").returncode:
        raise SystemExit("NOT LIVE FAIL: the board and GitHub differ")


def prepare() -> None:
    have = {p["key"] for p in api("/api/projects")}
    for key, name in PROJECTS.items():
        if key not in have:
            api("/api/projects", {"key": key, "name": name})
            for text in TASKS.get(key, ()):
                api(f"/api/projects/{key}/tasks", {"summary": text, "description": "Made-up work.", "done_when": "It is live.", "goal": "Customers can use it",
                                                   "owner": "coder", "waiting_on": "agent:coder", "no_epic": True})


def main() -> None:
    prepare()
    gits = {gh.repo: gh for gh in (shop(), books(), law(), news())}
    key = token()
    with tempfile.TemporaryDirectory() as t:
        folder = Path(t)
        sync(gits, key, folder, NOW)
        check(gits, folder)
        waiting = api("/api/not-live?rows=false")["waiting"]
        # Law Desk releases after half a year: its pull request left the connector's window long ago.
        gits["example/law"].open(4, "development", "main", days=0, title="Release").merge(4, days=0)
        sync(gits, key, folder, NOW)
        check(gits, folder)
        left = api("/api/not-live?rows=false")["waiting"]
        if (waiting, left) != (12, 11):
            raise SystemExit(f"NOT LIVE FAIL: {waiting} waited before the release and {left} after it, not 12 and 11")
        # And one more, so that the oldest on the page is old.
        gits["example/law"].open(5, "work-5", "development", days=120, title="Keep the notes of a call for ten years").merge(5, days=118)
        sync(gits, key, folder, NOW)
        check(gits, folder)
    print("NOT LIVE PASS")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{e.url}: {e.code} {e.read().decode()[:300]}") from None
