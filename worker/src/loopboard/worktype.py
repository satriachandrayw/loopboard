"""Change type of tasks and epics (docs/design-filing-format.md).

The kind of change the work makes: enhancement, bug, tech-debt, chore or security, with a derived class
(Initiative for enhancement, Operational for the rest). Not tasks.type (task or bug) and not tasks.work_kind
(code or other, the review rule).

Who sets it, strongest first: a person (`manual`, never overwritten), a source label of a linked GitHub issue
or pull request (`label`), the conventional-commit prefix of a linked pull request's title (`commit_prefix`),
and the AI pass (`ai`, with its probability as the confidence). `run` is the cron pass; `plan_rules`,
`clef_body` and `parse_clef` are its pure core, also used by the dry-run script.
"""
import json
import re

from . import kinds
from .model import AUTO_DONE_WHEN

TYPES = ("enhancement", "bug", "tech-debt", "chore", "security")
SOURCES = ("label", "commit_prefix", "ai", "manual")
CLASSES = ("initiative", "operational")
RULE_SOURCES = ("label", "commit_prefix")
ACTOR = "work-type"
VIA = "cron"
MAX_AI = 25  # AI calls per cron run
STATE_MAX = 2000  # characters of text sent to the model per task or epic
WRITE_CHUNK = 200  # statements per batch
DECISIVE = 0.5  # an AI value below this shows as unsure (D-6165); web/src/filingFormat.ts mirrors it
MODEL = "clef-flash"
MODEL_ID = "@cf/cloudflare/clef-flash"

# Labels as the repos use them (the PasPoto backlog uses exactly the five names); a few common aliases.
LABELS = {
    "enhancement": "enhancement", "feature": "enhancement", "feat": "enhancement",
    "bug": "bug", "bugs": "bug",
    "tech-debt": "tech-debt", "tech debt": "tech-debt", "techdebt": "tech-debt", "refactor": "tech-debt",
    "chore": "chore", "documentation": "chore", "docs": "chore", "dependencies": "chore", "ci": "chore",
    "security": "security", "vulnerability": "security",
}
PREFIXES = {"feat": "enhancement", "fix": "bug", "refactor": "tech-debt", "perf": "tech-debt", "chore": "chore",
            "docs": "chore", "ci": "chore", "build": "chore", "style": "chore", "test": "chore",
            "security": "security"}
# `fix(security): ...` or `feat(sec): ...` is security work whatever the type word.
SECURITY_SCOPES = ("security", "sec")
PREFIX = re.compile(r"^\s*(?:\[[^\]]{1,40}\]\s*)?([a-z]+)(?:\(([^)]{0,60})\))?!?:\s", re.IGNORECASE)
CRITERIA = {
    "enhancement": "New capability or a visible improvement for users: a feature, a new page, flow, report or "
                   "integration, or a change to how the product behaves for its users.",
    "bug": "Fixes something broken or wrong: an error, a crash, a regression, wrong output or wrong data.",
    "tech-debt": "Improves existing code or infrastructure without changing what users get: a refactor, "
                 "performance, cleanup, test coverage, or moving internals to a better design.",
    "chore": "Upkeep with no product change: dependency bumps, docs, CI, config, routine syncs, releases, "
             "data backfills or housekeeping.",
    "security": "Fixes or hardens security: a vulnerability, secrets, access control, authentication or "
                "permissions.",
    "unclear": "The text does not say what the work changes.",
}
INSTRUCTIONS = "What kind of change does this piece of software work make? Pick the one that fits best."
_AUTO_DESCRIPTION = ("Created from ", "Migrated from ")


def class_of(change_type: str | None) -> str | None:
    if change_type is None:
        return None
    return "initiative" if change_type == "enhancement" else "operational"


def _labels_of(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    return [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []


def from_labels(labels) -> str | None:
    """The type a label set names: security wins; else the one type the labels name, None when they name
    none or several."""
    found = {LABELS[k] for k in (x.strip().lower() for x in _labels_of(labels)) if k in LABELS}
    if "security" in found:
        return "security"
    return found.pop() if len(found) == 1 else None


def from_title(title: str | None) -> str | None:
    """The type a conventional-commit prefix names (`fix: ...`, `feat(web)!: ...`), else None."""
    m = PREFIX.match(title or "")
    if not m:
        return None
    word, scope = m.group(1).lower(), (m.group(2) or "").strip().lower()
    if word not in PREFIXES:
        return None
    return "security" if scope in SECURITY_SCOPES else PREFIXES[word]


def _counted(items):
    return sorted((i for i in items if i.get("filing") != "ignored" and i.get("status_category") != "canceled"),
                  key=lambda i: i["id"])


def rule_for(items, summary: str | None = None) -> tuple[str, str] | None:
    """(type, source) from a task's links: a label of a linked GitHub issue or pull request first, then the
    commit prefix of the oldest linked pull request that has one, then a commit prefix the task's own summary
    starts with (agents title cards and Orca items the same way); None when no rule applies."""
    links = _counted(items)
    for i in links:
        if kinds.is_(i, "request", "change"):
            t = from_labels(i.get("labels"))
            if t:
                return t, "label"
    for i in links:
        if kinds.is_(i, "change"):
            t = from_title(i.get("title"))
            if t:
                return t, "commit_prefix"
    t = from_title(summary)
    return (t, "commit_prefix") if t else None


class Plan:
    def __init__(self):
        self.changes: dict[int, tuple] = {}  # task id -> (type, source, confidence)
        self.need_ai: list[int] = []


def plan_rules(tasks, links_by_task) -> Plan:
    """What the rules change on these tasks, and which still need the AI pass. A manual value is never
    touched; a rule value replaces an AI value or an older rule value when it differs; a task whose rules
    stop applying keeps what it has. Decision tasks (a question for the owner) get no type."""
    p = Plan()
    for t in tasks:
        if t.get("reply_code") or t.get("change_type_source") == "manual":
            continue
        hit = rule_for(links_by_task.get(t["id"], []), t.get("summary"))
        if hit is not None:
            if (t.get("change_type"), t.get("change_type_source")) != hit:
                p.changes[t["id"]] = (hit[0], hit[1], None)
        elif t.get("change_type") is None:
            p.need_ai.append(t["id"])
    return p


def state_text(row: dict, links=()) -> str:
    """The text the model reads for a task or an epic: title, description, goal, done when, link titles."""
    parts = [f"Title: {row.get('summary') or row.get('title') or ''}"]
    desc = (row.get("description") or "").strip()
    if desc and not desc.startswith(_AUTO_DESCRIPTION):
        parts.append(f"Description: {desc}")
    if (row.get("goal") or "").strip():
        parts.append(f"Goal: {row['goal'].strip()}")
    dw = (row.get("done_when") or "").strip()
    if dw and dw != AUTO_DONE_WHEN:
        parts.append(f"Done when: {dw}")
    titles = [i["title"] for i in _counted(links) if i.get("title")][:3]
    if titles:
        parts.append("Linked work: " + "; ".join(titles))
    return "\n".join(parts)[:STATE_MAX]


def clef_body(state: str) -> dict:
    return {"model": MODEL, "state": state[:STATE_MAX],
            "questions": {"change_type": {"type": "choice", "instructions": INSTRUCTIONS, "criteria": CRITERIA}}}


def parse_clef(res) -> tuple[str, float] | None:
    """(type, confidence) from a Clef reply (`result.answers` or `answers`). An `unclear` answer gives the
    best real type with its own probability, so the subject is stored (as unsure) and not asked again."""
    if not isinstance(res, dict):
        return None
    if "result" in res and isinstance(res["result"], dict):
        res = res["result"]
    a = (res.get("answers") or {}).get("change_type")
    if not isinstance(a, dict):
        return None
    probs = {k: float(v) for k, v in (a.get("probabilities") or {}).items() if isinstance(v, (int, float))}
    choice = a.get("choice")
    if choice in TYPES:
        return choice, round(probs.get(choice, float(a.get("confidence") or 0)), 3)
    real = {k: v for k, v in probs.items() if k in TYPES}
    if not real:
        return None
    best = max(real, key=lambda k: (real[k], -TYPES.index(k)))
    return best, round(real[best], 3)


# --- the cron pass ---

EPICS_SQL = ("select id, key, title, goal, change_type, change_type_source, change_type_confidence from epics "
             "where change_type is null and manual_column != 'canceled' and board_column not in ('done', 'canceled') "
             "order by id")
EVENT = "insert into events(at, actor, via, subject_type, subject_id, kind, payload) "


def set_stmts(table: str, stype: str, sid: int, old: dict, new: tuple, *, now: int) -> list:
    """Set one task's or epic's change type unless a person set it meanwhile, with its event. A rule that keeps the
    type and only takes over who set it (an AI value a label confirms) writes no event: the row would change nothing
    a person reads (issue #25)."""
    typ, src, conf = new
    payload = {"change_type": {"from": old.get("change_type"), "to": typ}, "change_type_source": src,
               "change_type_confidence": conf}
    stmts = [
        (f"update {table} set change_type = ?, change_type_source = ?, change_type_confidence = ?, updated_at = ? "
         "where id = ? and coalesce(change_type_source, '') != 'manual'", (typ, src, conf, now, sid)),
    ]
    if old.get("change_type") != typ:
        stmts.append((EVENT + f"select ?, ?, ?, '{stype}', id, '{stype}.updated', ? from {table} "
                      "where id = ? and changes() > 0", (now, ACTOR, VIA, json.dumps(payload), sid)))
    return stmts


async def _write(repo, stmts):
    for n in range(0, len(stmts), WRITE_CHUNK):
        await repo.batch(stmts[n:n + WRITE_CHUNK])


async def run(repo, *, now: int, ai=None, max_ai: int = MAX_AI) -> dict:
    """Rules on every open task, then (with `ai`, an async callable taking a Clef body and returning its reply)
    the AI pass on at most `max_ai` untyped open tasks and epics. An AI error stops the AI pass for this run."""
    from .reads import load_tasks  # reads imports the views; a top-level import would be circular

    rows = [r for r in await load_tasks(repo, open_only=True, with_parked=False)
            if r["derived"].status not in ("done", "canceled")]
    by_id = {r["task"]["id"]: r for r in rows}
    p = plan_rules([r["task"] for r in rows], {tid: r["items"] for tid, r in by_id.items()})
    stmts = []
    for tid, new in p.changes.items():
        stmts += set_stmts("tasks", "task", tid, by_id[tid]["task"], new, now=now)
    out = {"rules": len(p.changes), "ai": 0, "ai_errors": 0, "ai_waiting": 0}
    if ai is not None and max_ai > 0:
        todo = [("task", tid) for tid in p.need_ai]
        epics = {e["id"]: e for e in await repo.query(EPICS_SQL)}
        todo += [("epic", eid) for eid in epics]
        for stype, sid in todo[:max_ai]:
            subject = by_id[sid]["task"] if stype == "task" else epics[sid]
            links = by_id[sid]["items"] if stype == "task" else ()
            try:
                hit = parse_clef(await ai(clef_body(state_text(subject, links))))
            except Exception:
                out["ai_errors"] += 1
                break
            if hit is None:
                out["ai_errors"] += 1
                continue
            table = "tasks" if stype == "task" else "epics"
            stmts += set_stmts(table, stype, sid, subject, (hit[0], "ai", hit[1]), now=now)
            out["ai"] += 1
        out["ai_waiting"] = max(0, len(todo) - out["ai"] - out["ai_errors"])
    else:
        out["ai_waiting"] = len(p.need_ai)
    await _write(repo, stmts)
    return out
