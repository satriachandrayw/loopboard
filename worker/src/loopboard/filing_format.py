"""The filing format check (docs/design-filing-format.md): what a task, an epic or a pull request misses of
the one template every new piece of work is filed in. Flags and counts only; nothing is refused.

A task needs an epic, a summary (a description of its own, not the line the worker writes for a task made
from a linked item), a done-when, an owner and a change type. An epic needs a goal, a design and a plan
link and a change type. A pull request carries a task or epic key ([KEY-n]) or a closes link. Recurring
upkeep links to one standing task per routine: a new per-revision task (`... rev 14`, a bump) whose
summary repeats an older task's is flagged as a likely duplicate (`find_duplicates`, kept by the cron in
tasks.likely_duplicate_of).
"""
import json
import re

from .model import AUTO_DONE_WHEN
from .worktype import DECISIVE

TASK_RULES = ("epic", "summary", "done_when", "owner", "type", "type_unsure", "duplicate")
EPIC_RULES = ("goal", "design", "plan", "type", "type_unsure")
PR_RULES = ("key",)
LABELS = {
    "epic": "No epic",
    "summary": "No summary: the description is the auto line",
    "done_when": "No done-when",
    "owner": "No owner",
    "type": "No type",
    "goal": "No goal",
    "design": "No design link",
    "plan": "No plan link",
    "key": "No [KEY-n] or closes link",
}
# Owners that name a connector, not who does the work (a task made from an item without an assignee).
SOURCE_OWNERS = {"github", "github-issues", "kanban", "orca", "paperclip", "hermes-asks", "asks", "planned",
                 "migration"}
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


def task_gaps(task: dict, *, since=None) -> list[str]:
    """The template parts an open task misses, in TASK_RULES order; [] for a decision task (a question for
    the owner, not work) and for a task created before `since`."""
    if task.get("reply_code") or not applies(task.get("created_at"), since):
        return []
    out = []
    if task.get("epic_id") is None:
        out.append("epic")
    desc = (task.get("description") or "").strip()
    if not desc or desc.startswith(_AUTO_DESCRIPTION):
        out.append("summary")
    if _blank(task.get("done_when")) or task["done_when"].strip() == AUTO_DONE_WHEN:
        out.append("done_when")
    owner = (task.get("owner") or "").strip()
    if not owner or owner in SOURCE_OWNERS:
        out.append("owner")
    if task.get("change_type") is None:
        out.append("type")
    elif _unsure(task):
        out.append("type_unsure")
    if task.get("likely_duplicate_of") is not None:
        out.append("duplicate")
    return out


def epic_gaps(epic: dict, docs, *, since=None) -> list[str]:
    """The template parts an open epic misses, in EPIC_RULES order; `docs` are its doc links."""
    if not applies(epic.get("created_at"), since):
        return []
    roles = {d["role"] for d in docs or ()}
    out = []
    if _blank(epic.get("goal")):
        out.append("goal")
    for role in ("design", "plan"):
        if role not in roles:
            out.append(role)
    if epic.get("change_type") is None:
        out.append("type")
    elif _unsure(epic):
        out.append("type_unsure")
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
    if item.get("source") != "github" or not applies(item.get("created_at"), since):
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


def find_duplicates(tasks, *, open_ids) -> dict[int, int]:
    """task id -> the standing task it repeats: for each open per-revision task, the oldest task of its
    project (any status, not merged away, not a decision task) with the same normalized summary of at
    least two words. The standing task itself is never flagged."""
    groups: dict[tuple, list[dict]] = {}
    for t in sorted(tasks, key=lambda t: t["id"]):
        if t.get("reply_code"):
            continue
        n = normalize(t["summary"])
        if len(n.split()) < 2:
            continue
        groups.setdefault((t["project_id"], n), []).append(t)
    out = {}
    for rows in groups.values():
        standing = next((t for t in rows if t.get("merged_into") is None), None)
        if standing is None:
            continue
        for t in rows:
            if t["id"] != standing["id"] and t["id"] in open_ids and per_revision(t["summary"]):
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
