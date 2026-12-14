"""Move epics and tasks from one project to another, with a dry run, an undo file and old-key redirects
(docs/design-project-moves.md). The logic is the Worker's own (loopboard.moves); this script only picks the
database and prints.

  uv run python scripts/move_project.py PLAN.json --sqlite COPY.db                 # dry run on a copy
  uv run python scripts/move_project.py PLAN.json --sqlite COPY.db --rehearse      # apply + undo on the copy
  uv run python scripts/move_project.py PLAN.json --d1                             # dry run on live D1
  uv run python scripts/move_project.py PLAN.json --d1 --apply --out DIR           # write; undo file in DIR
  uv run python scripts/move_project.py PLAN.json --d1 --undo DIR/move-undo-<ts>.json

PLAN.json: {"src": "OLD", "dst": "NEW", "epics": ["OLD-E6"], "tasks": ["OLD-130"], "keep": ["OLD-49"],
            "words": ["cekmitra"], "keep_decisions": ["D-12"], "reorganise": {"new_epics": [{"title": "...", "goal": "...",
            "waiting_on": "agent:hermes", "tasks": ["OLD-129"]}], "renames": {"NEW-E8": "New title"}}}
Tasks in `reorganise` may be named by their old keys.

--d1 reads CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID and LOOPBOARD_D1_DATABASE_ID from the environment.
--snapshot FILE.json builds the --sqlite copy first from {"<table>": [rows...]} (any subset of tables).
"""
import argparse
import asyncio
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from loopboard import moves  # noqa: E402

ACTOR = "hermes"
USER_AGENT = "loopboard-move-project/1"


class SqliteRepo:
    """loopboard.db.Repo's interface over a local SQLite file."""

    def __init__(self, path):
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("pragma synchronous = off")  # a throwaway copy: speed over durability

    async def query(self, sql, args=()):
        return [dict(r) for r in self.conn.execute(sql, tuple(args)).fetchall()]

    async def first(self, sql, args=()):
        rows = await self.query(sql, args)
        return rows[0] if rows else None

    async def execute(self, sql, args=()):
        return self.conn.execute(sql, tuple(args)).lastrowid

    async def batch(self, stmts):
        out = []
        self.conn.execute("begin")
        try:
            for sql, args in stmts:
                out.append(self.conn.execute(sql, tuple(args)).rowcount)
        except Exception:
            self.conn.execute("rollback")
            raise
        self.conn.execute("commit")
        return out


class RestRepo:
    """loopboard.db.Repo's interface over the Cloudflare D1 REST API (one request per call or batch)."""

    def __init__(self, env=os.environ):
        try:
            acc, db, self.token = env["CLOUDFLARE_ACCOUNT_ID"], env["LOOPBOARD_D1_DATABASE_ID"], env["CLOUDFLARE_API_TOKEN"]
        except KeyError as e:
            raise SystemExit(f"--d1 needs {e.args[0]} in the environment") from None
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/d1/database/{db}/query"

    def _post(self, body):
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST", headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.load(r)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"D1 HTTP {e.code}: {e.read()[:300]!r}") from None
        if not res.get("success"):
            raise RuntimeError(f"D1 error: {res.get('errors')}")
        return res["result"]

    async def query(self, sql, args=()):
        return self._post({"sql": sql, "params": list(args)})[0]["results"]

    async def first(self, sql, args=()):
        rows = await self.query(sql, args)
        return rows[0] if rows else None

    async def execute(self, sql, args=()):
        return self._post({"sql": sql, "params": list(args)})[0]["meta"].get("last_row_id")

    async def batch(self, stmts):
        res = self._post({"batch": [{"sql": s, "params": list(a)} for s, a in stmts]})
        return [r["meta"].get("changes") for r in res]


def load_snapshot(snapshot: Path, db: Path) -> None:
    """A fresh SQLite copy: every migration, then the snapshot's rows (columns as given)."""
    if db.exists():
        raise SystemExit(f"{db} exists; the copy is built fresh")
    conn = sqlite3.connect(db)
    conn.execute("pragma synchronous = off")
    for f in sorted((ROOT / "migrations").glob("*.sql")):
        conn.executescript(f.read_text())
    data = json.loads(snapshot.read_text())
    for table, rows in data.items():
        for r in rows:
            cols = list(r)
            conn.execute(f"insert into {table}({', '.join(cols)}) values ({', '.join('?' * len(cols))})",
                         [r[c] for c in cols])
    conn.commit()
    conn.close()


def listing(p: dict) -> str:
    out = [f"Move {p['spec']['src']} -> {p['spec']['dst']}"]
    if p["problems"]:
        out += ["", "PROBLEMS (nothing will be written):", *[f"  - {x}" for x in p["problems"]]]
    out += ["", f"Epics ({len(p['epics'])}):"]
    out += [f"  {e['old_key']} -> {e['new_key']}  {e['title']}" for e in p["epics"]]
    out += ["", f"Tasks ({len(p['tasks'])}):"]
    out += [f"  {t['old_key']} -> {t['new_key']}  [{t['status']}] {t['summary'][:90]}  ({t['why']})" for t in p["tasks"]]
    out += ["", f"Kept in {p['spec']['src']}, leaving their moved epic ({len(p['kept'])}):"]
    out += [f"  {k['key']}  {k['summary'][:90]}" for k in p["kept"]]
    out += ["", f"Items whose project or epic changes: {len(p['items'])} "
                f"({sum(1 for i in p['items'] if i['old']['filing'] in ('unfiled', 'ignored'))} unfiled or ignored)"]
    out += ["", f"Decisions moving project ({len(p['decisions'])}):"]
    out += [f"  {d['reply_code']}  {d['question'][:90]}" for d in p["decisions"]]
    out += ["", f"Moving with none of the words in them (check these belong) ({len(p['no_word'])}):"]
    out += [f"  {t['old_key']}  {t['summary'][:90]}  ({t['why']})" for t in p["no_word"]]
    out += ["", f"Left in {p['spec']['src']} with one of the words in them ({len(p['word_left'])}):"]
    out += [f"  {t['key']}  {t['summary'][:90]}" for t in p["word_left"]]
    return "\n".join(out)


def _spec(plan_file: dict) -> dict:
    return {k: plan_file.get(k, []) for k in ("epics", "tasks", "keep", "words", "keep_decisions")} | {
        "src": plan_file["src"], "dst": plan_file["dst"]}


async def _snapshot_keys(repo, dst) -> dict:
    rows = await repo.query("select t.key, e.key as epic from tasks t join projects p on p.id = t.project_id "
                            "left join epics e on e.id = t.epic_id where p.key = ? order by t.seq", (dst,))
    return {r["key"]: r["epic"] for r in rows}


async def run(args) -> int:
    plan_file = json.loads(Path(args.plan).read_text())
    if args.snapshot:
        load_snapshot(Path(args.snapshot), Path(args.sqlite))
    repo = SqliteRepo(args.sqlite) if args.sqlite else RestRepo()
    now = int(time.time())
    reorg = plan_file.get("reorganise") or {}
    if args.undo:
        saved = json.loads(Path(args.undo).read_text())
        await moves.undo(repo, saved["plan"], actor=ACTOR, now=now)
        await moves.unreorganise(repo, saved.get("reorganise") or {}, actor=ACTOR, now=now)
        print(json.dumps({"undone_tasks": len(saved["plan"]["tasks"]), "undone_epics": len(saved["plan"]["epics"]),
                          "reorganise_undone": saved.get("reorganise") or {}}))
        return 0
    p = await moves.plan(repo, **_spec(plan_file))
    print(listing(p))
    if p["problems"]:
        return 1
    if not (args.apply or args.rehearse):
        return 0
    if args.apply and not args.sqlite and not args.out:
        raise SystemExit("--apply on live D1 needs --out DIR for the undo file")
    undo_path = Path(args.out or ".") / f"move-undo-{now}.json"
    saved = {"plan": p, "reorganise": None}
    if args.apply:
        undo_path.write_text(json.dumps(saved, indent=1))
        print(f"\nundo file: {undo_path}")
    result = await moves.apply(repo, p, actor=ACTOR, now=now)
    log = await moves.reorganise(repo, project=plan_file["dst"], new_epics=reorg.get("new_epics", []),
                                 renames=reorg.get("renames", {}), actor=ACTOR, now=now) if reorg else {}
    saved["reorganise"] = log
    if args.apply:
        undo_path.write_text(json.dumps(saved, indent=1))
    print("\napplied:", json.dumps(result))
    print("reorganise:", json.dumps(log))
    after = await _snapshot_keys(repo, plan_file["dst"])
    moved = {t["new_key"] for t in p["tasks"]}
    print(f"\n{plan_file['dst']} after the move (moved tasks and their epic):")
    for k, epic in after.items():
        if k in moved:
            print(f"  {k}  epic {epic or '-'}")
    if args.rehearse:
        await moves.undo(repo, p, actor=ACTOR, now=now + 1)
        await moves.unreorganise(repo, log, actor=ACTOR, now=now + 1)
        back = await repo.query("select count(*) as n from tasks t join projects p on p.id = t.project_id "
                                "where p.key = ? and t.id in (" + ",".join(str(t["id"]) for t in p["tasks"]) + ")",
                                (plan_file["src"],))
        print(f"\nrehearsal undo: {back[0]['n']} of {len(p['tasks'])} tasks back in {plan_file['src']}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan")
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--sqlite", metavar="DB")
    where.add_argument("--d1", action="store_true")
    ap.add_argument("--snapshot", metavar="FILE.json", help="build the --sqlite copy from these rows first")
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--dry-run", action="store_true", help="the default: plan and print, write nothing")
    act.add_argument("--apply", action="store_true")
    act.add_argument("--rehearse", action="store_true", help="--sqlite only: apply, print, then undo")
    act.add_argument("--undo", metavar="UNDO.json")
    ap.add_argument("--out", metavar="DIR", help="where --apply writes its undo file")
    args = ap.parse_args(argv)
    if args.snapshot and not args.sqlite:
        ap.error("--snapshot needs --sqlite")
    if args.rehearse and not args.sqlite:
        ap.error("--rehearse runs only on a --sqlite copy")
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
