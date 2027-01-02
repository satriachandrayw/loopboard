"""The switches of each project: what is off, in a test, stopped, starting by itself or left over (loopboard#136; docs/api.md,
"Switches"). A connector sends each repo's list with every switch on or off; the board keeps the last one it could read.

What a switch is called on the page is worked out here when the page is read, never stored: a date that passed and a task that
was closed turn a switch red without a new report. It costs the page two queries, however many switches there are."""
import json
import re
from datetime import date, datetime, timedelta, timezone

from .model import DAY, MERGE_DEPTH, ValidationError, parse_ts
from .redact import redact

OWNER_TZ = timezone(timedelta(hours=7))  # WIB, the owner's calendar day, as on every other screen
SILENT = DAY  # no report at all for this long: what is shown may be old
SHOWN = ("stopped", "off", "testing", "starts", "cleanup")
_YOURS = re.compile(r"\byou\b|^your\b", re.I)
_TASKS = (  # by its key or the one it had, and for a merged one the task that goes on
    "with recursive up(asked, id, onto, n) as (select j.value, t.id, t.merged_into, 0 from (select distinct value from json_each(?)) j "
    "join tasks t on t.id = coalesce((select id from tasks where key = j.value), "
    "(select subject_id from key_redirects where subject_type = 'task' and old_key = j.value)) "
    f"union all select up.asked, t.id, t.merged_into, up.n + 1 from up join tasks t on t.id = up.onto where up.n < {MERGE_DEPTH}) "
    "select up.asked, t.key, t.summary as title, t.status, p.key as project_key from up join tasks t on t.id = up.id "
    "join projects p on p.id = t.project_id where up.onto is null")


# --- what a connector sends ---

async def resolve(repo, sent) -> dict[str, int]:
    """Project key -> id for every report, before anything is written. An unknown key is a 422."""
    keys = sorted({r.project for r in sent.reports})
    rows = await repo.query("select id, key from projects where key in (select value from json_each(?))", (json.dumps(keys),)) if keys else []
    found = {r["key"]: r["id"] for r in rows}
    if missing := [k for k in keys if k not in found]:
        raise ValidationError(f"unknown project {missing[0]}")
    return found


async def store(repo, *, source: str, sent, projects: dict[str, int], now: int) -> int:
    """Each report replaces its repo's row; the repos the source no longer names are dropped. One read and one batch."""
    had = {r["repo"]: r for r in await repo.query("select repo, list, others_on, read_at from switch_lists where source = ?", (source,))}
    stmts = [("delete from switch_lists where source = ? and repo not in (select value from json_each(?))", (source, json.dumps(sent.repos)))]
    for r in sent.reports:
        old = had.get(r.repo) or {"list": None, "others_on": 0, "read_at": None}
        state, problem = r.state, r.problem
        if state == "read":
            row = json.dumps(_kept(r, old), ensure_ascii=False), r.others_on, now
        else:
            if state == "none" and old["list"] is not None:
                state, problem = "failed", "The list is gone from the live branch"
            row = old["list"], old["others_on"], old["read_at"]
        stmts.append(("insert into switch_lists (repo, source, project_id, state, list, others_on, read_at, reported_at, problem) "
                      "values (?, ?, ?, ?, ?, ?, ?, ?, ?) on conflict(repo) do update set source = excluded.source, project_id = excluded.project_id, "
                      "state = excluded.state, list = excluded.list, others_on = excluded.others_on, read_at = excluded.read_at, "
                      "reported_at = excluded.reported_at, problem = excluded.problem",
                      (r.repo, source, projects[r.project], state, *row, now, problem)))
    await repo.batch(stmts)
    return len(sent.reports)


def _kept(r, old: dict) -> list[dict]:
    """The new list, with the last good words of each entry that can't be read now."""
    out = [s.model_dump(exclude_none=True) for s in r.switches]
    before = {s["key"]: s for s in json.loads(old["list"] or "[]")}
    for b in r.broken:
        if s := before.get(b.key):
            out.append({**s, "on": s["on"] if b.on is None else b.on, "kept_at": s.get("kept_at", old["read_at"])})
    return out


# --- what the page reads ---

def moment(v: str | None) -> dict | None:
    """`{at}`, or `{at, day: true}` for a day without a time: `at` is then the start of that day for the owner."""
    if v is None:
        return None
    if len(v) == 10:
        return {"at": int(datetime.combine(date.fromisoformat(v), datetime.min.time(), OWNER_TZ).timestamp()), "day": True}
    return {"at": parse_ts(v)}


def _over(m: dict, now: int) -> bool:
    """A day is over at its end, a moment at once."""
    return m["at"] + (DAY if m.get("day") else 0) <= now


def group(s: dict, now: int) -> str | None:
    """The first rule that matches (docs/connectors.md, "The list of switches"). None: a stop that is not in use."""
    if s.get("cleanup"):
        return "cleanup"
    if s["kind"] == "pause":
        return "stopped" if s["on"] else None
    if not s["on"]:
        return "off"
    if any(m and m["at"] > now for m in (moment(s.get("starts")), moment((s.get("test") or {}).get("start")))):
        return "starts"
    return "testing" if s["kind"] == "test" else "on"


def row(repo: str, s: dict, tasks: dict, now: int) -> dict | None:
    """One switch as the page shows it."""
    if (g := group(s, now)) is None:
        return None
    test = s.get("test") and {**s["test"], "start": moment(s["test"].get("start")), "result": moment(s["test"].get("result"))}
    nxt, starts, result = moment(s.get("next")), moment(s.get("starts")), (test or {}).get("result")
    begins = max((m for m in (starts, (test or {}).get("start")) if m and m["at"] > now), key=lambda m: m["at"], default=None)
    task = s.get("task") and (tasks.get(s["task"]) or {"key": s["task"], "title": None, "status": None, "project_key": None})
    # What he is told next: its own next date, else the date its kind has.
    news = nxt or (result if g == "testing" else begins if g == "starts" else None)
    late = g != "cleanup" and g != "on" and news is not None and _over(news, now)
    if late:
        due, due_is = news, "next" if nxt else "result"
    elif g == "testing" and result and not _over(result, now):
        due, due_is = result, "result"
    elif g == "starts":
        due, due_is = begins, "starts"
    else:
        due, due_is = news, "next"
    out = {"id": f"{repo}:{s['key']}", "key": s["key"], "repo": repo, "group": g, "name": s["name"], "what": s["what"], "on": s["on"], "kind": s["kind"],
           "since": moment(s.get("since")), "next": nxt, "due": due, "due_is": due and due_is, "test": test, "ended": moment(s.get("ended")), "task": task,
           "late": late, "forgotten": g == "off" and not s.get("on_hold") and not s.get("waits_for") and not s.get("next"),
           "task_closed": g in ("off", "stopped") and bool(task) and task["status"] in ("done", "canceled"),
           "yours": bool(_YOURS.search(s.get("next_is") or "")), "news": news}
    return out | {k: s[k] for k in ("waits_for", "next_is", "on_hold", "cleanup", "careful", "pull", "kept_at") if s.get(k)}


def _order(r: dict):
    """In each group what needs a look first: late, forgotten, its task closed. Then what has a date, what has none, what is on hold.
    What is left over: with a warning first, then the last one that ended."""
    if r["group"] == "cleanup":
        return not r.get("careful"), -((r["ended"] or {}).get("at") or 0), r["name"]
    rank = 0 if r["late"] else 1 if r["forgotten"] else 2 if r["task_closed"] else 3 if r["due"] else 5 if r.get("on_hold") else 4
    return rank, (r["due"] or {}).get("at") or 0, r["name"]


def _brief(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "at": r["news"], "next_is": r.get("next_is")}


def summary(lists: list[dict], tasks: dict, *, now: int, with_rows: bool) -> dict | None:
    """One project's switches over its repos, or None when none of them has a list."""
    if all(x["state"] == "none" for x in lists):
        return None
    every = [r for x in lists for s in json.loads(x["list"] or "[]") if (r := row(x["repo"], s, tasks, now))]
    by = {g: sorted((r for r in every if r["group"] == g), key=_order) for g in SHOWN}
    red = {g: sum(r["late"] or r["forgotten"] or r["task_closed"] for r in by[g]) for g in SHOWN}
    said = [r for g in SHOWN for r in by[g] if r["yours"] and r["news"]]
    out = {**{g: len(by[g]) for g in SHOWN}, "red": red, "forgotten": sum(r["forgotten"] for r in by["off"]),
           "careful": sum(bool(r.get("careful")) for r in by["cleanup"]),
           "on": sum(r["group"] == "on" for r in every), "others_on": sum(x["others_on"] for x in lists),
           "result": next((r["due"] for r in by["testing"] if r["due"]), None), "starts_at": next((r["due"] for r in by["starts"]), None),
           "stopped_since": min((r["since"] for r in by["stopped"] if r["since"]), key=lambda m: m["at"], default=None),
           "yours": min((_brief(r) for r in said if not _over(r["news"], now)), key=lambda b: b["at"]["at"], default=None),
           "overdue": sorted((_brief(r) for r in said if r["late"]), key=lambda b: b["at"]["at"]),
           "lists": [{"repo": x["repo"], "state": x["state"], "read_at": x["read_at"], "reported_at": x["reported_at"], "problem": x["problem"],
                      "silent": now - x["reported_at"] >= SILENT} for x in lists]}
    return out | ({"rows": [{k: v for k, v in r.items() if k != "news"} for g in SHOWN for r in by[g]]} if with_rows else {})


async def attach(repo, out: dict, *, project_key: str | None, with_rows: bool, now: int) -> None:
    """Adds `switches` to each project of GET /api/not-live: its summary, or null without a list. Nothing at all is added
    while no connector ever sent a list. Two queries at most."""
    lists = await repo.query("select l.repo, l.state, l.list, l.others_on, l.read_at, l.reported_at, l.problem, p.key as project_key "
                             "from switch_lists l join projects p on p.id = l.project_id order by l.repo")
    if not lists:
        return
    mine = [x for x in lists if project_key in (None, x["project_key"])]
    keys = {s["task"] for x in mine for s in json.loads(x["list"] or "[]") if s.get("task")}
    tasks = {r.pop("asked"): r for r in await repo.query(_TASKS, (json.dumps(sorted(keys)),))} if keys else {}
    for p in out["projects"]:
        p["switches"] = redact(summary([x for x in mine if x["project_key"] == p["key"]], tasks, now=now, with_rows=with_rows))
