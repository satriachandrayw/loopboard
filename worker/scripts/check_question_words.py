"""Does every open question's own card say what its question says now? (loopboard#121)

  cd worker && uv run --python 3.13 python scripts/check_question_words.py COPY.db [--as-is] [--json OUT.json]

COPY.db is an SQLite copy of the board: `wrangler d1 export <db> --remote --output copy.sql`, then `sqlite3 copy.db < copy.sql`.
The script reads it into memory and never writes to the file; nothing goes out.

It lists the cards that are behind in the copy, lets the rule of the Worker's cron put them right in memory, and compares again.
Before the release that shows what the rule will change. After it, use --as-is: the rule is not run, so the copy itself must be right.

A card is an open task made from an open question. Its question, how to answer it and its title are compared with the source's newest
words, except those changed by hand on the board, which are listed apart. Exit 0 when nothing differs at the end, 1 when something
does, 2 when the file cannot be used."""
import argparse
import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from loopboard import ask_tasks  # noqa: E402


class MemoryCopy:
    """loopboard.db.Repo over a copy of the file in memory, with the migrations the board has not had yet."""

    def __init__(self, path: str):
        self.con = sqlite3.connect(":memory:", isolation_level=None)
        self.con.row_factory = sqlite3.Row
        file = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            file.backup(self.con)
        finally:
            file.close()
        self.con.execute("select 1 from decisions limit 1")
        self.applied = []
        if self.con.execute("select 1 from sqlite_master where name = 'd1_migrations'").fetchone():
            had = {r["name"] for r in self.con.execute("select name from d1_migrations")}
            for f in sorted((ROOT / "migrations").glob("*.sql")):
                if f.name not in had:
                    self.con.executescript(f.read_text())
                    self.applied.append(f.name)

    async def query(self, sql, args=()):
        return [dict(r) for r in self.con.execute(sql, tuple(args))]

    async def first(self, sql, args=()):
        return next(iter(await self.query(sql, args)), None)

    async def execute(self, sql, args=()):
        return self.con.execute(sql, tuple(args)).lastrowid

    async def batch(self, stmts):
        self.con.execute("begin")
        try:
            out = [self.con.execute(sql, tuple(args)).rowcount for sql, args in stmts]
        except Exception:
            self.con.execute("rollback")
            raise
        self.con.execute("commit")
        return out


# Written on its own, not with the rule's SQL: a fault in the rule must show here.
CARDS = """select d.reply_code as code, t.id, t.key, t.question as card_question, d.question as question, t.answer_how as card_answer_how,
d.answer_how as answer_how, t.summary as card_title, i.title as title
from decisions d join items i on i.source = d.source and i.external_id = d.external_id join tasks t on t.origin_item_id = i.id
where d.status = 'open' and t.reply_code = d.reply_code and t.merged_into is null and t.status in ('todo', 'in_progress', 'review')
order by d.id"""
FIELDS = (("question", "question", "question"), ("answer_how", "answer_how", "how to answer"), ("title", "summary", "title"))


async def compare(repo) -> tuple[int, list[dict], list[dict]]:
    """(cards, what is behind, what differs because it was changed by hand)."""
    hand = set()
    for r in await repo.query("select subject_id, payload from events where subject_type = 'task' and kind = 'task.updated'"):
        p = json.loads(r["payload"])
        if not p.get("follows"):
            hand |= {(r["subject_id"], k) for k in p if p[k] is not None}
    cards = await repo.query(CARDS)
    behind, kept = [], []
    for c in cards:
        for theirs, mine, name in FIELDS:
            want, have = (c[theirs] or "").strip(), (c[f"card_{theirs}"] or "").strip()
            if want and want[:300].strip() != have:
                (kept if (c["id"], mine) in hand else behind).append(
                    {"code": c["code"], "card": c["key"], "what": name, "card_says": have, "source_says": want})
    return len(cards), behind, kept


def show(name: str, rows: list[dict]) -> None:
    for r in rows:
        print(f"\n{name} {r['code']} {r['card']}, {r['what']}\n   card    {r['card_says']}\n   source  {r['source_says']}")


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("copy")
    ap.add_argument("--as-is", action="store_true", help="compare only, without the rule")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    try:
        repo = MemoryCopy(a.copy)
        n, before, kept = await compare(repo)
        left = before
        if not a.as_is:
            await ask_tasks.settle(repo, now=int(time.time()))
            _, left, kept = await compare(repo)
    except (sqlite3.Error, OSError) as e:
        print(f"not a copy of the board this rule can read: {e}", file=sys.stderr)
        return 2
    show("BEHIND", before)
    show("BY HAND, stays", kept)
    if not a.as_is:
        show("STILL BEHIND after the rule", left)
    print(f"\n{n} open questions with a card. Behind in the copy: {len({r['code'] for r in before})}. Changed by hand: "
          f"{len({r['code'] for r in kept})}." + ("" if a.as_is else f" Behind after the rule: {len({r['code'] for r in left})}."))
    if a.json:
        Path(a.json).write_text(json.dumps({"cards": n, "behind": before, "by_hand": kept, "left": left}, ensure_ascii=False, indent=1))
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
