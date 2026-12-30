"""A pull request whose title names a tracker's issue belongs on that issue's task (loopboard#110; docs/design-auto-filing.md § A
pull request that names an issue).

The filing rule joins the two when one of them is still unfiled. This is the rest: both already have a task of their own, because
the pull request, or the request it was made for, came first. The older task stays, as in a merge by hand, and the newer one goes
into it with everything on it and an Undo. Only a title that names exactly one issue joins, and only in one project; every doubt
(two issues, two projects, "after OPS-3", two different requests) becomes a suggestion that says why. A person's Undo, "Not this"
or move of one of the two is final.

`plan` reads and decides; `settle` writes. The cron runs it under AUTO_FILING, and scripts/named_pairs.py prints the plan for a copy.
"""
import json
from collections import defaultdict
from dataclasses import dataclass, field

from . import kinds, writes
from .autofile import ACTOR, NO_SUGGEST, VIA, Auto, _auto_stmts
from .autofile_match import Match
from .model import OPEN_CATEGORIES, ValidationError
from .recompute import recompute_epics
from .redirects import rows_by_old_key
from .title_keys import keys_of, other_work

WINDOW = 14 * 86400  # a pull request merged longer ago stays where it is
MARK = "named-issue"  # `decided_by` of this rule's open suggestions, so that it takes back only its own
CHANGES_SQL = (
    "select i.id, i.source, i.external_id, i.record_kind, i.title, i.named_key, i.status_category, i.project_id, i.task_id, i.filing from items i "
    f"where {kinds.sql_is('i', 'change')} and i.filing != 'ignored' and i.status_category != 'canceled' and (i.last_activity_at >= ? or "
    f"i.status_category in ({', '.join(repr(c) for c in OPEN_CATEGORIES)}) and i.merged_at is null) "
    "and (i.named_key is not null or i.title glob '*[A-Z0-9]-[0-9]*') order by i.id")
ISSUES_SQL = ("select i.id, i.source, i.external_id, i.task_id from (select distinct value from json_each(?)) j cross join items i "
              "on i.source = substr(j.value, 1, instr(j.value, ':') - 1) and i.external_id = substr(j.value, instr(j.value, ':') + 1) "
              "where i.filing != 'ignored'")
TASKS_SQL = ("select t.id, t.key, t.summary, t.status, t.project_id, t.epic_id, t.created_at, t.done_confirmed_at, t.done_over_links_at, "
             "(select key from projects p where p.id = t.project_id) as project_key, (select key from epics e where e.id = t.epic_id) as epic_key "
             "from tasks t where t.id in (select value from json_each(?)) and t.status != 'canceled'")
ON_THEM_SQL = ("select id, source, external_id, record_kind, title, named_key, task_id from items where filing != 'ignored' "
               "and task_id in (select value from json_each(?))")
NAMED_TASKS_SQL = "select id, key, status, merged_into from tasks where key in (select value from json_each(?))"
RECORDS_SQL = ("select id, subject_type, subject_id, target_type, target_id, state, by_reader, decided_by from filing_suggestions where target_type = 'task' "
               "and (state != 'open' or decided_by = ?)")


@dataclass
class Pair:
    """A pull request and an issue its title names, on two tasks (or the pull request on none yet)."""
    change: dict
    issue: dict
    into: dict  # the task that stays
    gone: dict | None  # the task that goes into it; None when the pull request is unfiled
    why_not: str | None = None  # why it is only suggested

    @property
    def subject(self) -> tuple[str, int]:
        return ("task", self.gone["id"]) if self.gone else ("item", self.change["id"])

    @property
    def reasons(self) -> list[str]:
        name = f"{self.change['external_id']} names {self.issue['external_id']} in its title"
        return [name, self.why_not] if self.why_not else [name]


@dataclass
class Plan:
    joins: list[Pair] = field(default_factory=list)
    suggests: list[Pair] = field(default_factory=list)
    open: list[dict] = field(default_factory=list)  # this rule's suggestions that wait now


def _older_first(a: dict, b: dict) -> tuple[dict, dict]:
    return (a, b) if (a["created_at"], a["id"]) <= (b["created_at"], b["id"]) else (b, a)


def _same_tracker(a: str, b: str) -> bool:
    return a.rsplit("-", 1)[0] == b.rsplit("-", 1)[0]


def _closed_by_hand(t: dict) -> bool:
    return t["status"] == "done" and bool(t["done_confirmed_at"] or t["done_over_links_at"])


def _doubt(change, issue, mine, theirs, *, on, named) -> str | None:
    """Why the task of the pull request (`mine`) and the issue's (`theirs`) may be two pieces of work. `on`: task id -> its records;
    `named`: key -> id of a task the title names."""
    key = issue["external_id"]
    if other_work(change, key):
        return f"the title may only refer to {key}"
    if mine["project_id"] != theirs["project_id"]:
        return f"they are in two projects, {mine['project_key']} and {theirs['project_key']}"
    others = {t for k in keys_of(change) if k != key and (t := named.get(k)) is not None} - {mine["id"], theirs["id"]}
    if others:
        return "the title names another task as well"
    a, b = on[mine["id"]], on[theirs["id"]]
    if any(kinds.tracked_by_key(i) and i["external_id"] != key for i in a):
        return f"{mine['key']} has another issue already"
    tracked = {k for i in a if kinds.is_(i, "change") and i["id"] != change["id"] for k in keys_of(i) if k != key and _same_tracker(k, key)}
    if tracked:
        return f"another pull request on {mine['key']} names {sorted(tracked)[0]}"
    asked = [{i["external_id"] for i in rows if kinds.is_(i, "request")} for rows in (a, b)]
    if asked[0] and asked[1] and not asked[0] & asked[1]:
        return "each task was made for a request of its own"
    if _closed_by_hand(mine) != _closed_by_hand(theirs):
        return f"{(mine if _closed_by_hand(mine) else theirs)['key']} was confirmed done by hand"
    return None


async def _named_tasks(repo, keys) -> dict[str, int]:
    """key -> the live task it names today: a merged-away or moved task's key names the one its work is on."""
    if not keys:
        return {}
    rows = {r["key"]: r for r in await repo.query(NAMED_TASKS_SQL, (json.dumps(sorted(keys)),))}
    if missing := keys - rows.keys():
        rows |= await rows_by_old_key(repo, missing, "task", "s.id, s.key, s.status, s.merged_into")
    out = {}
    for k, r in rows.items():
        for _ in range(writes.MERGE_DEPTH):
            if r is None or not r["merged_into"]:
                break
            r = await repo.first("select id, status, merged_into from tasks where id = ?", (r["merged_into"],))
        if r is not None and r["status"] != "canceled":
            out[k] = r["id"]
    return out


async def plan(repo, *, now: int) -> Plan:
    changes = await repo.query(CHANGES_SQL, (now - WINDOW,))
    named = {c["id"]: keys_of(c) for c in changes}
    keys = {k for ks in named.values() for k in ks}
    issues = {i["external_id"]: i for i in await repo.query(ISSUES_SQL, (json.dumps(kinds.refs_by_key(sorted(keys))),))} if keys else {}
    records = await repo.query(RECORDS_SQL, (MARK,))
    out = Plan()
    found = [(c, [issues[k] for k in named[c["id"]] if k in issues]) for c in changes]
    ids = {t for c, mine in found if mine for t in (c["task_id"], *(i["task_id"] for i in mine)) if t}
    tasks = {t["id"]: t for t in await repo.query(TASKS_SQL, (json.dumps(sorted(ids)),))} if ids else {}
    on = defaultdict(list)
    for i in await repo.query(ON_THEM_SQL, (json.dumps(sorted(tasks)),)) if tasks else ():
        on[i["task_id"]].append(i)
    at = await _named_tasks(repo, {k for c, mine in found if mine for k in named[c["id"]]} - issues.keys())
    # What a person took apart, refused or moved: the pair in either direction, by its tasks and by its records.
    refused = {(r["subject_type"], r["subject_id"], r["target_id"]) for r in records if r["state"] in NO_SUGGEST}
    for c, mine in found:
        # One the board does not show (closed long ago, say) counts by its prefix.
        names = {k for k in named[c["id"]] if any(_same_tracker(k, i["external_id"]) for i in mine)}
        mine = [i for i in mine if i["task_id"] in tasks]
        if not mine or c["task_id"] and c["task_id"] not in tasks:
            continue
        here = tasks.get(c["task_id"])
        for i in mine:
            there = tasks[i["task_id"]]
            if here is there or ("item", c["id"], there["id"]) in refused or here and refused & {
                    ("task", here["id"], there["id"]), ("task", there["id"], here["id"]), ("item", i["id"], here["id"])}:
                continue
            if here is None:
                project = {"project_id": c["project_id"], "project_key": None}
                doubt = f"the title may only refer to {i['external_id']}" if other_work(c, i["external_id"]) \
                    else f"{i['external_id']} is in another project" if project["project_id"] != there["project_id"] \
                    else "the title names another task as well" if {at[k] for k in named[c["id"]] if k in at} - {there["id"]} else None
                pair = Pair(c, i, there, None, doubt)
            else:
                into, gone = _older_first(here, there)
                pair = Pair(c, i, into, gone, _doubt(c, i, here, there, on=on, named=at))
            if len(names) > 1:
                pair.why_not = "the title names two issues" if len(names) == 2 else f"the title names {len(names)} issues"
            (out.suggests if pair.why_not else out.joins).append(pair)
    out.open = [r for r in records if r["state"] == "open"]
    return out


def _suggest_stmt(p: Pair, rank: int, now: int) -> tuple:
    """Open, unless the pair has a record already. `by_reader`: the rule by words leaves such a row alone and the page shows its reasons."""
    return ("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, decided_by, created_at, "
            "updated_at, by_reader) values (?, ?, 'task', ?, 0.9, ?, 0, ?, 'open', ?, ?, ?, 1) on conflict(subject_type, subject_id, target_type, target_id) "
            "do update set reasons = excluded.reasons, rank = excluded.rank, by_reader = 1, decided_by = excluded.decided_by, updated_at = excluded.updated_at "
            "where filing_suggestions.state = 'open' and (filing_suggestions.reasons != excluded.reasons or filing_suggestions.rank != excluded.rank)",
            (*p.subject, p.into["id"], rank, json.dumps(p.reasons, ensure_ascii=False), MARK, now, now))


async def _join_stmts(repo, p: Pair, now: int) -> tuple[list, set]:
    if p.gone is None:
        t = p.into
        return _auto_stmts(Auto("item", p.change["id"], t["id"], Match(t["id"], 1.0, True, p.reasons), epic_id=t["epic_id"], project_id=t["project_id"]),
                           keys={"task": {t["id"]: t["key"]}}, now=now), {t["epic_id"]} - {None}
    a, b = await writes._task(repo, p.gone["key"]), await writes._task(repo, p.into["key"])
    stmts, took = await writes.merge_all(repo, a, b, actor=ACTOR, via=VIA, now=now, extra={"auto": True, "score": 1.0, "reasons": p.reasons})
    stmts += [
        ("delete from filing_suggestions where subject_type = 'task' and subject_id = ? and state = 'open'", (a["id"],)),
        ("insert into filing_suggestions(subject_type, subject_id, target_type, target_id, score, rank, sure, reasons, state, decided_by, created_at, updated_at, "
         "by_reader, detail) values ('task', ?, 'task', ?, 1, 1, 1, ?, 'auto', ?, ?, ?, 1, ?) on conflict(subject_type, subject_id, target_type, target_id) "
         "do update set state = 'auto', reasons = excluded.reasons, decided_by = excluded.decided_by, updated_at = excluded.updated_at, by_reader = 1, "
         "detail = excluded.detail",
         (a["id"], b["id"], json.dumps(p.reasons, ensure_ascii=False), ACTOR, now, now, json.dumps(took)))]
    return stmts, {a["epic_id"], b["epic_id"]} - {None}


async def settle(repo, *, now: int, mode: str | None) -> dict:
    """The cron. `auto` joins and suggests, `suggest` only suggests, anything else does nothing."""
    mode = (mode or "").strip().lower()
    if mode not in ("suggest", "auto"):
        return {"mode": "off"}
    p = await plan(repo, now=now)
    joined, epics, touched = 0, set(), set()
    for pair in p.joins:
        ids = {pair.into["id"], *([pair.gone["id"]] if pair.gone else [])}
        if mode == "auto":
            if ids & touched:
                continue  # one of the two has just changed: the next run looks at it as it is then
            try:
                stmts, near = await _join_stmts(repo, pair, now)
            except ValidationError as e:  # a merge that would hide a question, say
                pair.why_not = str(e)
            else:
                await repo.batch(stmts)
                joined, epics, touched = joined + 1, epics | near, touched | ids
                continue
        p.suggests.append(pair)
    wanted = {(*x.subject, x.into["id"]) for x in p.suggests}
    ranks: dict[tuple, int] = defaultdict(int)
    stmts = [("delete from filing_suggestions where id = ? and state = 'open'", (i,)) for r in p.open if (r["subject_type"], r["subject_id"], r["target_id"]) not in wanted
             for i in (r["id"],)]
    for x in p.suggests:
        if touched & {x.into["id"], *([x.gone["id"]] if x.gone else [])}:
            continue
        ranks[x.subject] += 1
        stmts.append(_suggest_stmt(x, ranks[x.subject], now))
    if stmts:
        await repo.batch(stmts)
    if epics:
        await recompute_epics(repo, epics, actor=ACTOR, via=VIA, now=now)
    return {"mode": mode, "joined": joined, "suggested": len(wanted)}
