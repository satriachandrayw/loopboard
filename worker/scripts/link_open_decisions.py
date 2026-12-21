"""One pass of today's decision link rule over the open decisions that have no card (LOOPBOARD-181, loopboard#33).

The link rule runs once, when a decision is created (`ingest.link_rule`). A decision created before a step of the
rule existed, or before the card it names was on the board, stays without a card. This runs the rule once more
over the open decisions that still have no task and no epic and were not filed by hand (`link_how` `project` or
`none`), and links each one the rule places, the way ingest links a new one: a `decision.linked` event, the
decision takes the card's project, and its mirror task follows the card's project and epic. Every write is
guarded on the decision being open, without a card and unchanged (`seq`) since the plan read it. It prints the
decisions it links and, grouped by where they were asked, the open ones it leaves without a card.

  uv run python scripts/link_open_decisions.py --sqlite COPY.db [--snapshot ROWS.json]   # dry run on a copy
  uv run python scripts/link_open_decisions.py --sqlite COPY.db --apply                  # write the copy, recount
  uv run python scripts/link_open_decisions.py --d1                                     # dry run on live D1
  uv run python scripts/link_open_decisions.py --d1 --apply --out DIR                   # write; undo file in DIR first
  uv run python scripts/link_open_decisions.py --d1 --undo DIR/link-undo-<ts>.json

The undo file restores each linked decision's own row (project, link_how; no task, no epic) with a
`decision.linked` event back; a mirror task that followed its card stays where it went (its old key keeps
resolving), and closes as usual when the decision is answered.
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

from loopboard import ask_tasks  # noqa: E402
from loopboard.ingest import link_rule, rule_input  # noqa: E402
from loopboard.recompute import recompute_epics  # noqa: E402
from move_project import RestRepo, SqliteRepo, load_snapshot  # noqa: E402

ACTOR = "hermes"
VIA = "api"
WHY = "the link rule, run once more over open decisions without a card (LOOPBOARD-181)"
OPEN_CARDLESS = (
    "select d.id, d.reply_code, d.question, d.options, d.target, d.project_id, d.link_how, d.seq, d.asked_kind, "
    "d.asked_name, d.created_at, p.key as project_key from decisions d left join projects p on p.id = d.project_id "
    "where d.status = 'open' and d.task_id is null and d.epic_id is null and d.link_how in ('project', 'none') "
    "order by d.created_at, d.id")
COUNT_OPEN_CARDLESS = ("select count(*) as n from decisions where status = 'open' and task_id is null "
                       "and epic_id is null")
GUARD = "reply_code = ? and status = 'open' and task_id is null and epic_id is null and seq = ?"
# Why an open decision with no card has none, by where it was asked (the report sorts the rest by hand).
LEFT_WHY = {
    "job": "asked by a scheduled job: an alert or a check about a system, not about one card",
    "telegram": "asked in a Telegram topic, and it names no card the board holds",
    "orca_chat": "asked in an Orca chat that several items share (or none), and it names no card the board holds",
    "orca_worker": "asked by an Orca worker that no item on the board started, and it names no card",
    None: "where it was asked is not known, and it names no card the board holds",
}


async def plan(repo) -> dict:
    """The open decisions without a card, the card today's rule gives each, and the ones it leaves. Writes nothing."""
    rows = await repo.query(OPEN_CARDLESS)
    news = {r["reply_code"]: rule_input(r["question"], json.loads(r["options"] or "[]"), r["target"],
                                        project_id=r["project_id"]) for r in rows}
    links, _, card_keys, _ = await link_rule(repo, news, out=Counter())
    projects = {p["id"]: p["key"] for p in await repo.query("select id, key from projects")}
    changes, left = [], []
    for r in rows:
        kind, card_id, how, card_project = links[r["reply_code"]]
        base = {"code": r["reply_code"], "question": r["question"], "asked_kind": r["asked_kind"],
                "asked_name": r["asked_name"]}
        if kind is None:
            left.append(base | {"project": r["project_key"], "why": LEFT_WHY.get(r["asked_kind"], LEFT_WHY[None])})
            continue
        changes.append(base | {
            "from": {"project_id": r["project_id"], "project": r["project_key"], "link_how": r["link_how"],
                     "seq": r["seq"]},
            "to": {"kind": kind, "id": card_id, "link_how": how, "project_id": card_project,
                   "project": projects.get(card_project), "card": card_keys.get(r["reply_code"], (None,))[0]}})
    return {"open_cardless": (await repo.first(COUNT_OPEN_CARDLESS))["n"], "candidates": len(rows),
            "changes": changes, "left": left}


def _link_stmts(ch, *, now) -> list:
    to, frm = ch["to"], ch["from"]
    task_id, epic_id = (to["id"], None) if to["kind"] == "task" else (None, to["id"])
    payload = {"from": {"project": frm["project"], "task": None, "link_how": frm["link_how"]},
               "to": {"project": to["project"], "task": to["card"], "link_how": to["link_how"]},
               "who": ACTOR, "why": WHY}
    return [
        ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
         f"select id, ?, ?, ?, 'decision.linked', ? from decisions where {GUARD}",
         (now, ACTOR, VIA, json.dumps(payload, sort_keys=True), ch["code"], frm["seq"])),
        ("update decisions set project_id = ?, task_id = ?, epic_id = ?, link_how = ?, updated_at = ?, "
         f"seq = (select coalesce(max(seq), 0) + 1 from decisions) where {GUARD}",
         (to["project_id"], task_id, epic_id, to["link_how"], now, ch["code"], frm["seq"])),
        # The mirror task follows the card's project (#54) and epic (#44), as on an ingest link.
        *ask_tasks.project_stmts([ch["code"]], actor=ACTOR, via=VIA, now=now),
        *ask_tasks.epic_stmts([ch["code"]], actor=ACTOR, via=VIA, now=now),
    ]


async def apply(repo, p, *, now) -> dict:
    """Link each planned decision, one batch each; a decision changed since the plan read it is skipped."""
    linked, skipped, epics = [], [], set()
    for ch in p["changes"]:
        before = await repo.first(f"select {ask_tasks.MIRROR_EPIC} from decisions d where d.reply_code = ?",
                                  (ch["code"],))
        res = await repo.batch(_link_stmts(ch, now=now))
        if res[1]:
            linked.append(ch["code"])
            card_epic = await repo.first(
                "select coalesce((select epic_id from tasks where id = d.task_id), d.epic_id) as e "
                "from decisions d where d.reply_code = ?", (ch["code"],))
            epics |= {before and before["mirror_epic_id"], card_epic and card_epic["e"]} - {None}
        else:
            skipped.append(ch["code"])
    if epics:
        await recompute_epics(repo, epics, actor=ACTOR, via=VIA, now=now)
    return {"linked": len(linked), "skipped": skipped,
            "open_cardless_after": (await repo.first(COUNT_OPEN_CARDLESS))["n"]}


async def undo(repo, p, *, now) -> dict:
    """Put each linked decision back as it was (no card, its old project and link_how), guarded on it still being
    open and linked to the card the plan gave it."""
    done = 0
    for ch in p["changes"]:
        to, frm = ch["to"], ch["from"]
        col = "task_id" if to["kind"] == "task" else "epic_id"
        guard = f"reply_code = ? and status = 'open' and {col} = ? and link_how = ?"
        payload = {"from": {"project": to["project"], "task": to["card"], "link_how": to["link_how"]},
                   "to": {"project": frm["project"], "task": None, "link_how": frm["link_how"]},
                   "who": ACTOR, "why": "undo: " + WHY}
        res = await repo.batch([
            ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
             f"select id, ?, ?, ?, 'decision.linked', ? from decisions where {guard}",
             (now, ACTOR, VIA, json.dumps(payload, sort_keys=True), ch["code"], to["id"], to["link_how"])),
            ("update decisions set project_id = ?, task_id = null, epic_id = null, link_how = ?, updated_at = ?, "
             f"seq = (select coalesce(max(seq), 0) + 1 from decisions) where {guard}",
             (frm["project_id"], frm["link_how"], now, ch["code"], to["id"], to["link_how"])),
        ])
        done += 1 if res[1] else 0
    return {"undone": done, "skipped": len(p["changes"]) - done}


def _short(v, n=90) -> str:
    v = (v or "").replace("\n", " ")
    return v if len(v) <= n else v[:n - 1] + "…"


def listing(p: dict) -> str:
    out = [f"Open decisions without a card: {p['open_cardless']} ({p['candidates']} not filed by hand)",
           f"Linked by today's rule: {len(p['changes'])}"]
    by_how = Counter(ch["to"]["link_how"] for ch in p["changes"])
    out += [f"  {how}: {n}" for how, n in sorted(by_how.items())]
    out += [f"  {ch['code']} -> {ch['to']['card']} ({ch['to']['project']}, {ch['to']['link_how']})  "
            f"{_short(ch['question'])}" for ch in p["changes"]]
    out += ["", f"Left without a card: {len(p['left'])}"]
    groups: dict = {}
    for x in p["left"]:
        groups.setdefault(x["asked_kind"], []).append(x)
    for kind, xs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        out.append(f"  {kind or 'unknown'} ({len(xs)}): {LEFT_WHY.get(kind, LEFT_WHY[None])}")
        out += [f"    {x['code']}  [{x['asked_name'] or '-'}]  {_short(x['question'], 80)}" for x in xs]
    return "\n".join(out)


async def run(args) -> int:
    if args.snapshot:
        load_snapshot(Path(args.snapshot), Path(args.sqlite))
    repo = SqliteRepo(args.sqlite) if args.sqlite else RestRepo()
    now = int(time.time())
    if args.undo:
        saved = json.loads(Path(args.undo).read_text())
        print(json.dumps(await undo(repo, saved, now=now)))
        return 0
    p = await plan(repo)
    print(listing(p))
    if args.json:
        Path(args.json).write_text(json.dumps(p, indent=1))
    if not args.apply:
        return 0
    undo_path = Path(args.out or ".") / f"link-undo-{now}.json"
    undo_path.write_text(json.dumps(p, indent=1))  # before any write
    print(f"\nundo file: {undo_path}")
    print("applied:", json.dumps(await apply(repo, p, now=now)))
    return 0


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--sqlite", metavar="DB")
    where.add_argument("--d1", action="store_true")
    ap.add_argument("--snapshot", metavar="FILE.json", help="build the --sqlite copy from these rows first")
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--dry-run", action="store_true", help="the default: plan and print, write nothing")
    act.add_argument("--apply", action="store_true")
    act.add_argument("--undo", metavar="UNDO.json")
    ap.add_argument("--out", metavar="DIR", help="where --apply writes its undo file")
    ap.add_argument("--json", metavar="FILE", help="also write the plan as JSON")
    args = ap.parse_args(argv)
    if args.snapshot and not args.sqlite:
        ap.error("--snapshot needs --sqlite")
    if args.apply and args.d1 and not args.out:
        ap.error("--apply on live D1 needs --out DIR for the undo file")
    return args


def main(argv=None) -> int:
    return asyncio.run(run(parse(argv)))


if __name__ == "__main__":
    sys.exit(main())
