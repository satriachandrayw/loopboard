"""Do optional questions stand under Later without counting as waiting on the owner? (loopboard#122)

  cd worker && uv run --python 3.13 python scripts/check_optional_questions.py COPY.db [--now EPOCH]

COPY.db is an SQLite copy of the board: `wrangler d1 export <db> --remote --output copy.sql`, then `sqlite3 copy.db < copy.sql`.
The script reads it into memory and never writes to the file; nothing goes out. A copy from before the release works too: the
migrations it lacks are applied in memory.

In memory it notes everything that says something waits on the owner: the sidebar's count and each row behind it, per epic how many
tasks wait on him, and per open task and epic whether it does. Then it adds made-up optional questions through the real ingest: one
about a task that waits on him, one about a task that does not, one about no task. All of that must be as before, each must be under
Later with its choices, each moves up when it becomes required and back, and each can be answered. Last, the optional questions the
copy has of its own are listed. Exit 0 when all holds, 1 when something does not, 2 when the file cannot be used."""
import argparse
import asyncio
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from check_question_words import MemoryCopy  # noqa: E402
from loopboard import kinds, reads  # noqa: E402
from loopboard.auth import Principal  # noqa: E402
from loopboard.ingest import ingest_items  # noqa: E402
from loopboard.model import ItemIn  # noqa: E402
from loopboard.routes.decisions import DecisionAnswerIn, answer  # noqa: E402

CODE = "check-optional-{}"
CHOICES = ["Yes", "No"]


async def waits(repo, now: int) -> dict[str, dict]:
    """Every count and mark that says something waits on the owner, by what it is."""
    page = await reads.needs_you_page(repo, now=now, limit=1)
    out = {"sidebar": {"to answer now": page["to_answer"]},
           "row": {f"{r['kind']} {r['ref']} {r['reply_code']}": r["ask_kind"] for r in await reads.needs_you(repo, now=now) if not r.get("optional")},
           "epic": {}, "project page": {}, "task": {}}
    for col in (await reads.board(repo, now=now))["columns"]:
        for c in col["cards"]:
            out["epic"][c["key"]] = {"column": col["column"], **{k: c.get(k) for k in ("waiting_on", "flags", "review_owner", "progress", "stalled", "decisions_open")},
                                     "asks": [a["text"] for a in c.get("needs_input") or ()]}
    for p in await repo.query("select key from projects order by key"):
        for e in (await reads.project_epics(repo, project_key=p["key"], now=now))["epics"]:
            out["epic"].setdefault(e["key"], {})["on_you"] = e["on_you"]
        s = await reads.project_status(repo, project_key=p["key"], now=now)
        out["project page"][p["key"]] = {"headline": s["headline"], "needs": [n["key"] for n in s["needs"]]}
        for lane in (await reads.tasks_board(repo, project_key=p["key"], now=now))["lanes"]:
            for t in (t for ts in lane["tasks"].values() for t in ts if not t.get("optional")):
                out["task"][t["key"]] = {k: t.get(k) for k in ("waiting_on", "waits_on_you", "flags", "decision_ask", "decisions_open", "needs_input")}
    return out


def differences(a: dict, b: dict) -> list[str]:
    return [f"{what} {k}: {a[what].get(k)} became {b[what].get(k)}" for what in a for k in sorted(a[what].keys() | b[what].keys())
            if a[what].get(k) != b[what].get(k)]


async def places(repo, now: int) -> list[tuple[str, str | None]]:
    """(project, task or None) for the made-up questions."""
    out: dict[str, tuple] = {}
    for r in await reads.load_tasks(repo, open_only=True, with_parked=False):
        t = r["task"]
        if r["derived"].status in reads.OPEN_TASK and t["epic_id"] and not t["question"]:
            out.setdefault("his" if reads.waits_on_you(t, r["items"], r["derived"], now) else "other", (t["project_key"], t["key"]))
    first = await repo.first("select key from projects order by id limit 1")
    return [*out.values(), (first["key"], None)]


async def check(repo, now: int) -> list[str]:
    source = (await repo.first(f"select source, count(*) as n from decisions where source in ('{kinds.ANSWERS}', 'asks') group by source order by n desc")
              or {"source": kinds.ANSWERS})["source"]
    where = await places(repo, now)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))

    async def send(optional: bool) -> None:
        await ingest_items(repo, source=source, actor="check", via="ingest", now=now, items=[ItemIn(
            external_id=CODE.format(n), title=f"Made-up question {n}?", question=f"Made-up question {n}?", answer_how="Answer it.", reply_code=CODE.format(n),
            status_category="todo", raw_status="open", waiting_on="human:owner", project_key=project, last_activity_at=at,
            decision={"status": "open", "task": task, "options": CHOICES, **({"optional": True} if optional else {})})
            for n, (project, task) in enumerate(where, 1)])

    async def mine() -> dict:
        return {r["reply_code"]: r for r in await reads.needs_you(repo, now=now) if r["reply_code"] in {CODE.format(n) for n in range(1, len(where) + 1)}}

    wrong: list[str] = []
    before = await waits(repo, now)
    await send(True)
    wrong += differences(before, await waits(repo, now))
    rows = await mine()
    for n, (_, task) in enumerate(where, 1):
        r = rows.get(CODE.format(n))
        if r is None or r["ask_kind"] != "later" or not r.get("optional") or r["decision"]["options"] != CHOICES:
            wrong.append(f"question {n} (about {task or 'no task'}) is not under Later with its choices")
    await send(False)
    up = [r for r in (await mine()).values() if r["ask_kind"] == "decide"]
    if len(up) != len(where):  # the count may rise by less: a required question stands for a card about the same task
        wrong.append(f"made required, {len(up)} of {len(where)} moved up")
    await send(True)
    wrong += [f"back to optional, {d}" for d in differences(before, await waits(repo, now))]
    for code, r in (await mine()).items():
        got = await answer(code, DecisionAnswerIn(option="a", expected_seq=r["decision"]["seq"]), p=Principal(name="check", scopes=frozenset(), kind="access"),
                           repo=repo, now=now)
        if not isinstance(got, dict) or (got["status"], got["answer"]) != ("answered", CHOICES[0]):
            wrong.append(f"{code} could not be answered")
    if left := await mine():
        wrong.append(f"still listed after its answer: {', '.join(left)}")
    print(f"To answer now: {before['sidebar']['to answer now']}, with and without {len(where)} optional questions "
          f"(about {', '.join(t or 'no task' for _, t in where)}).")
    return wrong


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("copy")
    ap.add_argument("--now", type=int, default=int(time.time()))
    a = ap.parse_args(argv)
    try:
        repo = MemoryCopy(a.copy)
        own = [r for r in await reads.needs_you(repo, now=a.now) if r.get("optional")]
        wrong = await check(repo, a.now)
    except (sqlite3.Error, OSError) as e:
        print(f"not a copy of the board this check can read: {e}", file=sys.stderr)
        return 2
    print(f"Optional questions of the board itself: {len(own)}")
    for r in own:
        print(f"   {r['reply_code']} {r['ref']}  {r['question']}")
    for w in wrong:
        print(f"WRONG  {w}")
    print("NOT RIGHT" if wrong else "OPTIONAL PASS")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
