"""Cancel the empty tasks that are on the board already (GitHub issue #96).

Since #96 the board cancels a task it made when the last work on it is filed elsewhere. This does the same, by the same
rule (`empty_tasks.EMPTY`), for the ones left behind before that. The note says where the record is now. It prints what it
would do; nothing is written without --apply.

  uv run python scripts/cancel_empty_tasks.py --sqlite COPY.db [--apply]          # on a copy
  uv run python scripts/cancel_empty_tasks.py --d1                                # dry run on live D1: the count and the list
  uv run python scripts/cancel_empty_tasks.py --d1 --apply --out DIR --expect 4   # write; stops when the count is another one
  uv run python scripts/cancel_empty_tasks.py --d1 --undo DIR/empty-undo-<ts>.json

The undo opens each of them again as it was, unless something changed its status since.
--d1 reads CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID and LOOPBOARD_D1_DATABASE_ID from the environment.
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from loopboard import empty_tasks as et  # noqa: E402
from loopboard.recompute import recompute_epics  # noqa: E402
from move_project import RestRepo, SqliteRepo  # noqa: E402

ACTOR, VIA = "hermes", "api"
PLAN = ("select tasks.id, tasks.key, tasks.status, tasks.epic_id, tasks.summary, i.source, i.external_id, i.filing, n.key as now_on "
        "from tasks join items i on i.id = tasks.origin_item_id left join tasks n on n.id = i.task_id "
        f"where {et.EMPTY} order by tasks.id")


def reason_of(r: dict) -> tuple[str, str | None]:
    if r["now_on"]:
        return et.WENT, r["now_on"]
    return et.IGNORED if r["filing"] == "ignored" else et.UNFILED, None


async def apply(repo, rows, *, now) -> int:
    done = 0
    for r in rows:
        reason, to = reason_of(r)
        res = await repo.batch(et.cancel_stmts(r["id"], item=r, to=to, reason=reason, actor=ACTOR, via=VIA, now=now))
        done += 1 if res[1] else 0
    await recompute_epics(repo, {r["epic_id"] for r in rows} - {None}, actor=ACTOR, via=VIA, now=now)
    return done


async def undo(repo, rows, *, now) -> int:
    done = 0
    for r in rows:
        payload = json.dumps({"from": "canceled", "to": r["status"], "reason": "undo of the clean-up of empty tasks"})
        res = await repo.batch([
            ("update tasks set status = ?, updated_at = ? where id = ? and status = 'canceled' and merged_into is null", (r["status"], now, r["id"])),
            ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
             "select ?, ?, ?, 'task', ?, 'task.status_changed', ? where changes() > 0", (now, ACTOR, VIA, r["id"], payload))])
        done += 1 if res[0] else 0
    await recompute_epics(repo, {r["epic_id"] for r in rows} - {None}, actor=ACTOR, via=VIA, now=now)
    return done


async def run(args) -> int:
    repo, now = SqliteRepo(args.sqlite) if args.sqlite else RestRepo(), int(time.time())
    if args.undo:
        print("opened again:", await undo(repo, json.loads(Path(args.undo).read_text()), now=now))
        return 0
    rows = await repo.query(PLAN)
    print(f"Empty tasks: {len(rows)}")
    for r in rows:
        reason, to = reason_of(r)
        print(f"  {r['key']} ({r['status']}) {r['source']}:{r['external_id']}: {reason}{to or ''}  {r['summary'][:80]}")
    if not args.apply:
        return 0
    if args.expect is not None and args.expect != len(rows):
        print(f"stopped, nothing written: {args.expect} expected")
        return 1
    file = Path(args.out or ".") / f"empty-undo-{now}.json"
    file.write_text(json.dumps(rows, indent=1))  # before any write
    print(f"undo file: {file}\ncanceled: {await apply(repo, rows, now=now)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--sqlite", metavar="DB")
    where.add_argument("--d1", action="store_true")
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--apply", action="store_true")
    act.add_argument("--undo", metavar="UNDO.json")
    ap.add_argument("--expect", type=int, metavar="N", help="with --apply: write only when there are exactly N")
    ap.add_argument("--out", metavar="DIR", help="where --apply writes its undo file")
    args = ap.parse_args(argv)
    if args.apply and args.d1 and (not args.out or args.expect is None):
        ap.error("--apply on live D1 needs --out DIR for the undo file, and --expect N")
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
