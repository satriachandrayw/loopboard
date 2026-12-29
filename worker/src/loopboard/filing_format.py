"""The filing format check (docs/design-filing-format.md): what a task, an epic or a pull request misses of
the one template every new piece of work is filed in. Flags and counts only; nothing is refused.

What is missing (`missing`) is listed and counted. How it is written, an unnamed owner and an unsure type (NOTES) are kept
apart for agents: readable next to it, never counted (loopboard#107, `split`).

A task needs an epic (or the word that it fits none), a summary (a description of its own, not the line the worker writes for a task made
from a linked item), a done-when, an owner and a change type. An epic needs a goal, a design or a plan
link (none when it is a collection of small fixes) and a change type. A pull request carries a task or epic key ([KEY-n]) or a closes link. Recurring
upkeep links to one standing task per routine: a new per-revision task (`... rev 14`, a bump) whose
summary repeats an older task's is flagged as a likely duplicate (`find_duplicates`, kept by the cron in
tasks.likely_duplicate_of). A task also needs a goal, and its goal, description and done when (with its one check at the end) are checked
against the writing standard (writing_standard.py, docs/design-writing-standard.md); an epic's goal too. A
missing check at the end is flagged only on tasks filed since the standard started (ws.STANDARD_SINCE), and so
is an epic goal over ws.EPIC_GOAL_CHARS characters.
"""
import json
import re

from . import kinds
from .model import AUTO_DONE_WHEN
from .worktype import DECISIVE
from . import writing_standard as ws

TASK_RULES = ("epic", "goal", "summary", "done_when", "owner", "type", "type_unsure", "duplicate", "goal_plain",
              "description_plain", "done_plain", "check")
EPIC_RULES = ("goal", "design_or_plan", "type", "type_unsure", "goal_plain")
PR_RULES = ("key",)
# For agents: an owner, an unsure type and the writing standard, its closing check included. The rest is a missing part.
NOTES = ("owner", "type_unsure", "goal_plain", "description_plain", "done_plain", "check")
LABELS = {
    "epic": "No epic",
    "summary": "No summary: the description is the auto line",
    "done_when": "No done-when",
    "owner": "No owner",
    "type": "No type",
    "goal": "No goal",
    "design_or_plan": "No design or plan link",
    "key": "No [KEY-n] or closes link",
    "goal_plain": "Goal is not one short sentence",
    "description_plain": "Description is not 2-5 short plain sentences",
    "done_plain": "Done when is not 1-5 short outcomes",
    "check": "No one check at the end",
}
_AUTO_DESCRIPTION = ("Created from ", "Migrated from ")
_KEY = re.compile(r"(?<![A-Za-z0-9_-])[A-Z][A-Z0-9]{1,9}-E?\d{1,6}(?![A-Za-z0-9_-])")
_PREFIX = re.compile(r"^\s*[A-Za-z]+(?:\([^)]{0,60}\))?!?:\s*")
_REV = re.compile(r"\brev(?:ision)?\.?\s*\d+", re.IGNORECASE)
_REVISION = re.compile(r"\brev(?:ision)?\.?\s*\d+|\bbump(?:s|ed)?\b|\d{4}-\d{2}-\d{2}|\bv?\d+\.\d+(?:\.\d+)*\b"
                       r"|\bweek[- ]?\d+", re.IGNORECASE)


def applies(created_at, since) -> bool:
    """A row is checked when no start time is set, or it was created at or after it."""
    return since is None or (created_at or 0) >= since


def _blank(v) -> bool:
    return not (v or "").strip()


def _unsure(row) -> bool:
    return (row.get("change_type_source") == "ai" and row.get("change_type") is not None
            and (row.get("change_type_confidence") or 0) < DECISIVE)


def split(gaps) -> tuple[list[str], list[str]]:
    """(the missing parts, the notes for agents) of a list of gaps, each in rule order."""
    return [g for g in gaps if g not in NOTES], [g for g in gaps if g in NOTES]


def fits_no_epic(task: dict) -> bool:
    """Someone said that this task belongs to no epic, so a missing one is no gap (tasks.no_epic)."""
    return task.get("epic_id") is None and task.get("no_epic") == 1


def task_gaps(task: dict, *, since=None, items=()) -> list[str]:
    """The template parts an open task misses, in TASK_RULES order; [] for a decision task (a question for
    the owner, not work) and for a task created before `since`."""
    if task.get("reply_code") or not applies(task.get("created_at"), since):
        return []
    out = []
    if task.get("epic_id") is None and not fits_no_epic(task):
        out.append("epic")
    if _blank(task.get("goal")):
        out.append("goal")
    desc = (task.get("description") or "").strip()
    if not desc or desc.startswith(_AUTO_DESCRIPTION):
        out.append("summary")
    if _blank(task.get("done_when")) or task["done_when"].strip() == AUTO_DONE_WHEN:
        out.append("done_when")
    owner = (task.get("owner") or "").strip()
    if not owner or kinds.only_a_source(owner, items):
        out.append("owner")
    if task.get("change_type") is None:
        out.append("type")
    elif _unsure(task):
        out.append("type_unsure")
    if task.get("likely_duplicate_of") is not None:
        out.append("duplicate")
    if ws.goal_problems(task.get("goal")):
        out.append("goal_plain")
    if ws.description_problems(task.get("description")):
        out.append("description_plain")
    if ws.done_problems(task.get("done_when")):
        out.append("done_plain")
    if ws.check_missing(task.get("done_when")) and (task.get("created_at") or 0) >= ws.STANDARD_SINCE:
        out.append("check")  # only on tasks filed since the standard started
    return out


def epic_gaps(epic: dict, docs, *, since=None) -> list[str]:
    """The template parts an open epic misses, in EPIC_RULES order; `docs` are its doc links. The epic's own
    `spec_url` and `plan_url` count as its design and plan links."""
    if not applies(epic.get("created_at"), since):
        return []
    roles = {d["role"] for d in docs or ()}
    if not _blank(epic.get("spec_url")):
        roles.add("design")
    if not _blank(epic.get("plan_url")):
        roles.add("plan")
    out = []
    if _blank(epic.get("goal")):
        out.append("goal")
    if not roles & {"design", "plan"} and epic.get("collection") != 1:
        out.append("design_or_plan")
    if epic.get("change_type") is None:
        out.append("type")
    elif _unsure(epic):
        out.append("type_unsure")
    # The goal's character cap (it fits the board card) applies only to epics filed since the standard started.
    cap = ws.EPIC_GOAL_CHARS if (epic.get("created_at") or 0) >= ws.STANDARD_SINCE else None
    if ws.goal_problems(ws.epic_goal(epic.get("goal")), max_chars=cap):
        out.append("goal_plain")
    return out


def _closes(raw) -> list:
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def pr_gaps(item: dict, *, since=None) -> list[str]:
    """`["key"]` for a pull request that names no task or epic key (as its title prefix or anywhere in its
    title) and closes no issue; [] otherwise and for other sources."""
    if not kinds.is_(item, "change") or not applies(item.get("created_at"), since):
        return []
    if item.get("named_key") or _KEY.search(item.get("title") or "") or _closes(item.get("closes")):
        return []
    return ["key"]


def label(rule: str, row: dict | None = None) -> str:
    row = row or {}
    if rule == "duplicate":
        return f"Likely duplicate of {row.get('likely_duplicate_key') or 'an older task'}: link recurring upkeep " \
               "to its standing task"
    if rule == "type_unsure":
        pct = round((row.get("change_type_confidence") or 0) * 100)
        return f"Type unsure: AI says {row.get('change_type')} ({pct}%)"
    return LABELS[rule]


# --- likely duplicates of recurring upkeep ---

def per_revision(summary: str | None) -> bool:
    """A summary that names one revision of something recurring: `rev 13`, `revision 4`, a bump, a version,
    a date or a week number."""
    return bool(_REVISION.search(summary or ""))


def normalize(summary: str | None) -> str:
    """The summary without what changes per revision: the commit prefix, keys, `rev N`, every token with a
    digit and punctuation, lowercased."""
    s = _KEY.sub(" ", _PREFIX.sub("", summary or "", count=1))
    s = _REV.sub(" ", s).lower()
    s = re.sub(r"\S*\d\S*", " ", s)
    s = re.sub(r"[^a-z]+", " ", s)
    return " ".join(s.split())


# Words that say what is done to a routine, not which routine it is.
GENERIC = {"a", "an", "and", "at", "by", "for", "from", "in", "into", "of", "on", "the", "to", "with", "live", "sync",
           "syncs", "synced", "routine", "routines", "update", "updates", "updated", "doc", "docs", "rev", "revision",
           "mirror", "repo", "copy", "version", "bump", "bumps", "bumped", "release", "group", "groups", "across",
           "directory", "directories", "deps", "dependencies"}
OVERLAP = 0.8  # share of the smaller side's routine words both summaries have


def routine_words(summary: str | None) -> set[str]:
    """The words of a normalized summary that name the routine (GENERIC words dropped)."""
    return {w for w in normalize(summary).split() if w not in GENERIC and len(w) > 1}


def same_routine(a: dict, b: dict) -> bool:
    """Two summaries name the same recurring thing: the same normalized text of two words or more (`bump vite
    from to in web`), or routine words that overlap by OVERLAP of the smaller side, which has two or more
    (`sync backlog triage routine with live rev 13` and `sync CTO - GitHub Backlog Triage to live rev 16`)."""
    if a["_norm"] == b["_norm"] and len(a["_norm"].split()) >= 2:
        return True
    small = min(len(a["_words"]), len(b["_words"]))
    return small >= 2 and len(a["_words"] & b["_words"]) >= OVERLAP * small


def find_duplicates(tasks, *, open_ids) -> dict[int, int]:
    """task id -> the standing task it repeats: for each open per-revision task, the oldest older per-revision
    task of its project (any status, not merged away, not a decision task) that names the same routine
    (same_routine). The first revision of a routine is the standing task and is never flagged; a design or
    plan task that only mentions the routine is never the match."""
    by_project: dict[int, list[dict]] = {}
    for t in sorted(tasks, key=lambda t: t["id"]):
        if t.get("reply_code"):
            continue
        by_project.setdefault(t["project_id"], []).append(
            {**t, "_norm": normalize(t["summary"]), "_words": routine_words(t["summary"])})
    out = {}
    for rows in by_project.values():
        for t in rows:
            if t["id"] not in open_ids or not per_revision(t["summary"]):
                continue
            standing = next((s for s in rows if s["id"] < t["id"] and s.get("merged_into") is None
                             and per_revision(s["summary"]) and same_routine(s, t)), None)
            if standing is not None:
                out[t["id"]] = standing["id"]
    return out


async def run(repo, *, now: int) -> dict:
    """Cron: keep tasks.likely_duplicate_of in step with find_duplicates (set, moved or cleared), one event
    per change. Two selects (every task's summary, and the open ones through load_tasks), one batch."""
    from .reads import load_tasks

    rows = await repo.query("select id, project_id, summary, reply_code, merged_into, likely_duplicate_of from tasks")
    open_ids = {r["task"]["id"] for r in await load_tasks(repo, open_only=True, with_parked=False)
                if r["derived"].status not in ("done", "canceled")}
    want = find_duplicates(rows, open_ids=open_ids)
    stmts = []
    for r in rows:
        new = want.get(r["id"])
        if new == r["likely_duplicate_of"]:
            continue
        stmts += [
            ("update tasks set likely_duplicate_of = ? where id = ?", (new, r["id"])),
            ("insert into events(at, actor, via, subject_type, subject_id, kind, payload) "
             "values (?, 'filing-format', 'cron', 'task', ?, 'task.updated', ?)",
             (now, r["id"], json.dumps({"likely_duplicate_of": {"from": r["likely_duplicate_of"], "to": new}}))),
        ]
    for n in range(0, len(stmts), 200):
        await repo.batch(stmts[n:n + 200])
    return {"duplicates": len(want), "changed": len(stmts) // 2}
