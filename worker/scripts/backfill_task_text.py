"""One-off backfill for the source-text release (docs/design-source-text.md): tasks made from an item before it
still say "Created from <origin>" and have no goal or criteria. For each such task this fills, from its origin
item's source text, only the fields that still hold their default (an empty goal, the "Created from" description,
the auto done when); a task whose every field is then its default or its source's follows its source like a new one.
A task made from a pull request (no text) takes the text of its oldest linked issue that holds text, as the ingest
does (ingest.PR_TASK_OF_ISSUE). `--all` lists every task it fills and every one that stays "Created from" only.

  uv run python scripts/backfill_task_text.py --sqlite COPY.db [--snapshot ROWS.json]   # dry run on a copy
  uv run python scripts/backfill_task_text.py --d1                                     # dry run on live D1
  uv run python scripts/backfill_task_text.py --d1 --apply --out DIR                   # write; undo file in DIR first
  uv run python scripts/backfill_task_text.py --d1 --undo DIR/text-undo-<ts>.json

The text is the item's stored `body` and `done_means`, which the first sync after the release stores.
--texts FILE.json gives it for items that have none yet (a dry run before that sync):
{"<source>:<external_id>": {"body": "...", "done_means": "..."}}.
--d1 reads CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID and LOOPBOARD_D1_DATABASE_ID from the environment.
"""
import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from loopboard.model import AUTO_DONE_WHEN  # noqa: E402
from loopboard.writes import source_task_text  # noqa: E402
from move_project import RestRepo, SqliteRepo, load_snapshot  # noqa: E402

ACTOR = "hermes"
CHUNK = 40  # tasks per write batch (two statements each)
CANDIDATES = (
    "select t.id, t.key, t.status, t.goal, t.description, t.done_when, t.text_from_source, "
    "i.source, i.external_id, i.url, i.body, i.done_means from tasks t join items i on i.id = t.origin_item_id "
    "where t.description like 'Created from %' and t.merged_into is null order by t.id")
# Issues with text linked to a candidate task, oldest link first: the text of a task made from a pull request.
LINKED_ISSUES = (
    "select i.task_id, i.source, i.external_id, i.url, i.body, i.done_means from items i "
    "where i.source = 'github-issues' and coalesce(trim(i.body), '') != '' and i.task_id in "
    "(select id from tasks where description like 'Created from %' and merged_into is null) order by i.id")
FIELDS = ("goal", "description", "done_when", "text_from_source")
# Why a task keeps only its "Created from" line, by the source of the item it was made from.
NO_TEXT = {"github": "a pull request, with no linked issue that holds text",
           "paperclip": "a Paperclip issue: the connector sends no text",
           "hermes-asks": "an ask: the connector sends no text (its question is on the task)"}


def _blank(v) -> bool:
    return v is None or not str(v).strip()


async def plan(repo, *, texts: dict) -> dict:
    """Every candidate task, what it gets, and counts per source. Writes nothing."""
    rows = await repo.query(CANDIDATES)
    issues: dict = {}
    for i in await repo.query(LINKED_ISSUES):
        issues.setdefault(i["task_id"], i)
    changes, counts, empty = [], {}, []
    for r in rows:
        ref = f"{r['source']}:{r['external_id']}"
        given = texts.get(ref) or {}
        item = {"source": r["source"], "external_id": r["external_id"], "url": r["url"],
                "body": r["body"] if r["body"] is not None else given.get("body"),
                "done_means": r["done_means"] if r["done_means"] is not None else given.get("done_means")}
        if r["source"] == "github" and item["body"] is None and item["done_means"] is None and r["id"] in issues:
            i = issues[r["id"]]
            item = {k: i[k] for k in ("source", "external_id", "url", "body", "done_means")}
            ref = f"github-issues:{i['external_id']} (linked to {ref})"
        c = counts.setdefault(r["source"], Counter())
        c["candidates"] += 1
        new = source_task_text(item)
        old = {k: r[k] for k in FIELDS}
        to = dict(old)
        if new["text_from_source"]:
            if _blank(old["goal"]) and new["goal"]:
                to["goal"] = new["goal"]
            if not new["description"].startswith("Created from "):
                to["description"] = new["description"]
            if (_blank(old["done_when"]) or old["done_when"].strip() == AUTO_DONE_WHEN) and \
                    new["done_when"] != AUTO_DONE_WHEN:
                to["done_when"] = new["done_when"]
            # Every field its default or already the source's: nothing a person wrote, so it follows the source.
            defaults = (_blank(old["goal"]) or old["goal"] == new["goal"]) and \
                (_blank(old["done_when"]) or old["done_when"].strip() in (AUTO_DONE_WHEN, new["done_when"]))
            to["text_from_source"] = 1 if defaults else old["text_from_source"]
        if _blank(to["goal"]) and (_blank(to["done_when"]) or to["done_when"].strip() == AUTO_DONE_WHEN) \
                and to["description"].startswith("Created from "):
            empty.append({"key": r["key"], "status": r["status"], "ref": ref,
                          "why": "its source holds no text" if r["source"] not in NO_TEXT else NO_TEXT[r["source"]]})
        if to == old:
            c["nothing new" if new["text_from_source"] else "no text"] += 1
            continue
        c["fill"] += 1
        changes.append({"id": r["id"], "key": r["key"], "status": r["status"], "source": r["source"],
                        "ref": ref, "old": old, "new": to})
    return {"counts": {s: dict(c) for s, c in sorted(counts.items())}, "changes": changes, "empty": empty}


def _stmts(ch, *, frm, to, now, note) -> list:
    sets = ", ".join(f"{k} = ?" for k in FIELDS)
    payload = {k: {"from": frm[k], "to": to[k]} for k in FIELDS if to[k] != frm[k]} | {"via_script": note}
    return [
        ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
         "select ?, ?, 'api', 'task', id, 'task.updated', ? from tasks where id = ? and description = ?",
         (now, ACTOR, json.dumps(payload), ch["id"], frm["description"])),
        (f"update tasks set {sets}, updated_at = ? where id = ? and description = ?",
         (*(to[k] for k in FIELDS), now, ch["id"], frm["description"])),
    ]


async def _write(repo, changes, *, forward: bool, now) -> dict:
    """Apply (or, forward=False, undo) each change, guarded on the task's description being the one the plan
    read, so a task edited in between is skipped and counted."""
    done = 0
    for i in range(0, len(changes), CHUNK):
        part = changes[i:i + CHUNK]
        stmts = []
        for ch in part:
            frm, to = (ch["old"], ch["new"]) if forward else (ch["new"], ch["old"])
            stmts += _stmts(ch, frm=frm, to=to, now=now, note="backfill_task_text" + ("" if forward else " undo"))
        res = await repo.batch(stmts)
        done += sum(1 for n in res[1::2] if n)
    return {"changed": done, "skipped": len(changes) - done}


async def apply(repo, p, *, now) -> dict:
    return await _write(repo, p["changes"], forward=True, now=now)


async def undo(repo, p, *, now) -> dict:
    return await _write(repo, p["changes"], forward=False, now=now)


def _short(v, n=160) -> str:
    v = (v or "").replace("\n", " / ")
    return v if len(v) <= n else v[:n - 1] + "…"


def full_listing(p: dict) -> str:
    """Every task the plan fills, with the goal it gets, then every one that stays "Created from" only and why."""
    out = [f"Fills ({len(p['changes'])}):"]
    for ch in p["changes"]:
        out.append(f"  {ch['key']}  [{ch['status']}]  -> goal: {_short(ch['new']['goal'], 110)!r}  ({ch['ref']})")
    out += ["", f"Stays \"Created from\" only ({len(p['empty'])}):"]
    out += [f"  {e['key']}  [{e['status']}]  {e['ref']}  {e['why']}" for e in p["empty"]]
    return "\n".join(out)


def listing(p: dict, samples: int = 5) -> str:
    out = ["Tasks whose description still starts with \"Created from\", per source:"]
    for s, c in p["counts"].items():
        out.append(f"  {s}  candidates {c.get('candidates', 0)}  fill {c.get('fill', 0)}  "
                   f"nothing new {c.get('nothing new', 0)}  no text {c.get('no text', 0)}")
    total = Counter()
    for c in p["counts"].values():
        total.update(c)
    out.append(f"  all  candidates {total['candidates']}  fill {total['fill']}  nothing new {total['nothing new']}  "
               f"no text {total['no text']}")
    out.append("  (fill: gets text; nothing new: its text adds nothing to the task; no text: the source sent none)")
    # Samples spread over the sources: one of each in turn.
    by_source: dict[str, list] = {}
    for ch in p["changes"]:
        by_source.setdefault(ch["source"], []).append(ch)
    picked, queues = [], [list(v) for v in by_source.values()]
    while len(picked) < samples and any(queues):
        for q in queues:
            if q and len(picked) < samples:
                picked.append(q.pop(0))
    out += ["", f"Samples ({len(picked)} of {len(p['changes'])}):"]
    for ch in picked:
        out.append(f"  {ch['key']}  [{ch['status']}]  {ch['ref']}")
        for k in ("goal", "description", "done_when"):
            if ch["old"][k] != ch["new"][k]:
                out.append(f"    {k}: {_short(ch['old'][k])!r}")
                out.append(f"      -> {_short(ch['new'][k])!r}")
        out.append(f"    follows its source: {'yes' if ch['new']['text_from_source'] else 'no'}")
    return "\n".join(out)


async def run(args) -> int:
    if args.snapshot:
        load_snapshot(Path(args.snapshot), Path(args.sqlite))
    repo = SqliteRepo(args.sqlite) if args.sqlite else RestRepo()
    now = int(time.time())
    if args.undo:
        saved = json.loads(Path(args.undo).read_text())
        print(json.dumps({"undone": await undo(repo, saved, now=now)}))
        return 0
    texts = json.loads(Path(args.texts).read_text()) if args.texts else {}
    p = await plan(repo, texts=texts)
    print(listing(p, args.samples))
    if args.all:
        print("\n" + full_listing(p))
    if args.json:
        Path(args.json).write_text(json.dumps(p, indent=1))
    if not args.apply:
        return 0
    undo_path = Path(args.out or ".") / f"text-undo-{now}.json"
    undo_path.write_text(json.dumps(p, indent=1))  # before any write
    print(f"\nundo file: {undo_path}")
    print("applied:", json.dumps(await apply(repo, p, now=now)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--sqlite", metavar="DB")
    where.add_argument("--d1", action="store_true")
    ap.add_argument("--snapshot", metavar="FILE.json", help="build the --sqlite copy from these rows first")
    ap.add_argument("--texts", metavar="FILE.json", help="source text for items that have none stored yet")
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--dry-run", action="store_true", help="the default: plan and print, write nothing")
    act.add_argument("--apply", action="store_true")
    act.add_argument("--undo", metavar="UNDO.json")
    ap.add_argument("--out", metavar="DIR", help="where --apply writes its undo file")
    ap.add_argument("--json", metavar="FILE", help="also write the plan as JSON")
    ap.add_argument("--samples", type=int, default=5)
    ap.add_argument("--all", action="store_true", help="list every task filled and every one left empty")
    args = ap.parse_args(argv)
    if args.snapshot and not args.sqlite:
        ap.error("--snapshot needs --sqlite")
    if args.apply and args.d1 and not args.out:
        ap.error("--apply on live D1 needs --out DIR for the undo file")
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
