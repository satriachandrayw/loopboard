"""The text of a task that several records share (docs/design-source-text.md, A task that shares an issue).

An agent's item often says nothing itself, while the issue it was made for says what the work is. `compose` takes each
part from the first record that has it, `run` writes it. A task whose text a person wrote is never touched: `run` only
fills a task that still follows its source, or one that holds nothing but the defaults.
"""
import json

from . import kinds
from .model import AUTO_DONE_WHEN
from .source_text import DONE_WHEN_MAX, GOAL_MAX, _cut_words, same_words
from .writes import source_task_text

FIELDS = ("goal", "description", "done_when")
STUB = "Created from "
# A task still at its defaults: no goal, the "Created from" description, the automatic done when. Nothing a person or the
# rewrite tool wrote, so a source's text may fill it even with `text_from_source = 0` (made before the text came).
AT_DEFAULTS = ("(coalesce(trim(goal), '') = '' and description like 'Created from %' "
               "and coalesce(trim(done_when), '') in ('', ?))")


def _has(a: str, column: str) -> str:
    return f"coalesce(trim({a}.{column}, ' ' || char(9, 10, 13)), '') != ''"


# Another record of the task holds text the task may use: a request, or a piece of work with its own done when.
_HELPS = (f"({kinds.sql_is('l', 'request')} and {_has('l', 'body')} "
          f"or {kinds.sql_is('l', 'work', 'run')} and {_has('l', 'done_means')})")
# Only the record it was made from does, so ingest writes that record's text and nothing else (ingest._follow_source_text).
# And the filing reader pointed at no words of it, which only `run` adds.
ALONE = ("(not exists (select 1 from filing_reads r where r.subject_type = 'task' and r.subject_id = tasks.id "
         "and (r.goal is not null or r.done_when is not null)) and (not exists (select 1 from items l where l.task_id = tasks.id and l.id != tasks.origin_item_id "
         f"and {_HELPS}) or exists (select 1 from items o where o.id = tasks.origin_item_id and {kinds.sql_is('o', 'change')})))")

SQL = ("select tasks.id as task, tasks.goal, tasks.description, tasks.done_when, tasks.origin_item_id as origin, "
       "l.id, l.source, l.external_id, l.record_kind, l.url, l.body, l.done_means, l.issue_ref, "
       "(select r.goal from filing_reads r where r.subject_type = 'task' and r.subject_id = tasks.id) as goal_said, "
       "(select r.done_when from filing_reads r where r.subject_type = 'task' and r.subject_id = tasks.id) as done_said "
       "from tasks join items l on l.task_id = tasks.id "
       f"where (l.id = tasks.origin_item_id or {_HELPS}) and tasks.merged_into is null and tasks.origin_item_id is not null "
       f"and (tasks.text_from_source = 1 or {AT_DEFAULTS})")
SENT = (" and tasks.id in (select i.task_id from json_each(?) j cross join items i "
        "on i.source = ? and i.external_id = j.value)")
GAPS = (" and (coalesce(trim(tasks.goal), '') = '' or tasks.description like 'Created from %' "
        "or coalesce(trim(tasks.done_when), '') in ('', ?))")


def compose(origin: dict, links: list[dict]) -> tuple[dict, dict]:
    """(goal, description, done when and `text_from_source`; the record that gave the description) of a task made from
    `origin`, whose other records are `links`. The origin's own words come first. What it leaves out comes from the
    request it was made for: the one it links, or the only one on the task. A request with no done when takes that of
    the oldest piece of work made for it. A task made from a change takes its request's text before the
    change's own."""
    links = sorted((i for i in links if i["id"] != origin["id"]), key=lambda i: i["id"])
    requests = [i for i in links if kinds.is_(i, "request") and (i["body"] or "").strip()]
    if kinds.is_(origin, "change"):
        first = requests[0] if requests else origin
        return source_task_text(first), first
    out, giver = source_task_text(origin), origin
    mine = [i for i in requests if i["external_id"] == origin.get("issue_ref")] or requests
    if len(mine) == 1 and not kinds.is_(origin, "request"):
        theirs = source_task_text(mine[0])
        if out["description"].startswith(STUB) and not theirs["description"].startswith(STUB):
            # With no words of its own, a goal could only be the first line of its done when.
            out, giver = {**out, "description": theirs["description"], "goal": theirs["goal"] or out["goal"]}, mine[0]
        out["goal"] = out["goal"] or theirs["goal"]
        if out["done_when"] == AUTO_DONE_WHEN:
            out["done_when"] = theirs["done_when"]
    if out["done_when"] == AUTO_DONE_WHEN and kinds.is_(origin, "request"):
        done = next((i["done_means"] for i in links if i["issue_ref"] == origin["external_id"] and (i["done_means"] or "").strip()), None)
        if done:
            out["done_when"] = source_task_text({**origin, "body": None, "done_means": done})["done_when"]
    out["text_from_source"] = int(bool(out["goal"]) or not out["description"].startswith(STUB)
                                  or out["done_when"] != AUTO_DONE_WHEN)
    return out, giver


def addsame_words(new: dict, rows: list[dict]) -> dict:
    """What the rules find no words for, in the source's own words as the filing reader pointed at them (reader.py), while a
    record of the task still says so."""
    text = same_words("\n".join(f"{r['body'] or ''}\n{r['done_means'] or ''}" for r in rows))
    goal, done = (q if (q := rows[0][k]) and same_words(q) in text else None for k in ("goal_said", "done_said"))
    if goal and not new["goal"]:
        new = {**new, "goal": _cut_words(goal, GOAL_MAX), "text_from_source": 1}
    if done and new["done_when"] == AUTO_DONE_WHEN:
        new = {**new, "done_when": _cut_words(done, DONE_WHEN_MAX), "text_from_source": 1}
    return new


async def run(repo, *, actor: str, via: str, now: int, source: str | None = None, sent=(), tasks=None) -> int:
    """Write what `compose` gives, and for these `tasks` (ids) only when given; the number of tasks changed. With `source`, for the tasks of the records `sent` in
    this request; without, for every task that may be open and still misses a part (the cron). One select, and one
    batch only when something changes."""
    if tasks is not None:
        sql, args = SQL + " and tasks.id in (select value from json_each(?))", (AUTO_DONE_WHEN, json.dumps(tasks))
    elif source is None:
        from .reads import MAYBE_OPEN

        sql, args = SQL + GAPS + " and " + MAYBE_OPEN.replace("t.", "tasks."), (AUTO_DONE_WHEN, AUTO_DONE_WHEN)
    else:
        sql, args = SQL + SENT, (AUTO_DONE_WHEN, json.dumps(sorted(sent)), source)
    found: dict[int, list] = {}
    for r in await repo.query(sql + " order by l.id", args):
        found.setdefault(r["task"], []).append(r)
    stmts = []
    for tid, rows in found.items():
        origin = next((r for r in rows if r["id"] == r["origin"]), None)
        if origin is None:
            continue
        new, giver = compose(origin, rows)
        new = addsame_words(new, rows)
        if not new["text_from_source"] or all(new[k] == rows[0][k] for k in FIELDS):
            continue
        payload = {"from_source": f"{giver['source']}:{giver['external_id']}",
                   **{k: {"from": rows[0][k], "to": new[k]} for k in FIELDS}}
        where = f"id = ? and goal is ? and description is ? and done_when is ? and (text_from_source = 1 or {AT_DEFAULTS})"
        wargs = (tid, *(rows[0][k] for k in FIELDS), AUTO_DONE_WHEN)
        stmts += [
            ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
             f"select ?, ?, ?, 'task', id, 'task.updated', ? from tasks where {where}",
             (now, actor, via, json.dumps(payload), *wargs)),
            (f"update tasks set goal = ?, description = ?, done_when = ?, text_from_source = 1, updated_at = ? where {where}",
             (*(new[k] for k in FIELDS), now, *wargs)),
        ]
    for n in range(0, len(stmts), 200):
        await repo.batch(stmts[n:n + 200])
    return len(stmts) // 2
