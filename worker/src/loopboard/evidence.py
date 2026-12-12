"""Lifecycle evidence (docs/design-lifecycle-evidence.md): the stage of an open task and the evidence it lacks.

Pure functions over data the reads already load (derived status, parked flag, linked items) and the task's and
its epic's doc links. Evidence is only ever shown: nothing here refuses, delays or sends anything."""
from dataclasses import dataclass, field

from .derive import TaskDerived

RULES = ("tracker", "design", "plan", "agent", "pr", "artifact")
STAGES = ("backlog", "ready", "in_progress", "review")
LABELS = {
    "tracker": "No tracker issue linked",
    "design": "No design note linked",
    "plan": "No plan note linked",
    "agent": "No agent linked to the running work",
    "pr": "No pull request linked",
    "artifact": "No artifact linked",
    "pr_or_artifact": "No pull request or artifact linked",
    "owner_work": "Done by the owner: no agent needed",
    "no_repo": "This project has no repo: no tracker issue needed",
    "before_rules": "Created before the evidence rules",
}
OPEN = ("backlog", "todo", "in_progress", "blocked", "review")
# Q2 (b): any open link from an agent source is the agent, a parked Orca item and a blocked card included.
# ORCA_WORKERS_ONLY = True would count only Orca workers (an external_id with a `/`), Q2 (a).
AGENT_SOURCES = ("kanban", "paperclip", "orca")
ORCA_WORKERS_ONLY = False
# Q3 (b): the epic's design and plan count for its tasks, and a bug needs only a plan.
BUG_NEEDS_DESIGN = False
_DURABLE = ("tracker", "design", "plan")


@dataclass
class Evidence:
    stage: str
    missing: list[str] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    exempt: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"stage": self.stage, "missing": list(self.missing), "checks": [dict(c) for c in self.checks],
                "exempt": [dict(x) for x in self.exempt]}


def stage_of(derived: TaskDerived, parked: bool) -> str | None:
    """`backlog` (open and parked), `ready` (derived todo), `in_progress`, `review`; None when done or canceled."""
    if derived.status in ("done", "canceled"):
        return None
    if parked:
        return "backlog"
    return {"todo": "ready", "in_progress": "in_progress", "review": "review"}.get(derived.status)


def _ref(i: dict) -> str:
    return f"{i['source']}:{i['external_id']}"


def _counted(items):
    return [i for i in items if i.get("filing") != "ignored"]


def _tracker(items):
    return next((i for i in _counted(items) if i["source"] == "github-issues"), None)


def _is_agent(i: dict) -> bool:
    if i["source"] not in AGENT_SOURCES or i["status_category"] not in OPEN:
        return False
    if i["source"] == "paperclip" and str(i["external_id"]).startswith("approval:"):
        return False  # a Paperclip approval is an ask, not the work
    if i["source"] == "orca" and ORCA_WORKERS_ONLY and "/" not in str(i["external_id"]):
        return False
    return True


def _pr(items):
    return next((i for i in _counted(items) if i["source"] == "github" and i["status_category"] != "canceled"),
                None)


def _doc(role, docs, epic_docs, *, epic_counts=True):
    d = next((d for d in docs if d["role"] == role), None)
    if d is not None:
        return d, "task"
    if epic_counts:
        d = next((d for d in epic_docs if d["role"] == role), None)
        if d is not None:
            return d, "epic"
    return None, None


def work_kind(task: dict, items: list[dict]) -> str | None:
    """`code`, `other`, or None (unknown): the stored kind, else `code` when the task has a pull request link."""
    if task.get("work_kind"):
        return task["work_kind"]
    return "code" if any(i["source"] == "github" for i in _counted(items)) else None


def task_evidence(task: dict, items: list[dict], derived: TaskDerived, *, parked: bool, docs: list[dict],
                  epic_docs: list[dict], has_repo: bool, since: int | None) -> Evidence | None:
    """The evidence of an open task at its stage, or None for a decision task (a question for the owner) and
    a done or canceled one. Durable rules (tracker, design, plan) carry forward to later stages; live rules
    (agent; pr or artifact) apply only at their own stage."""
    if task.get("reply_code"):
        return None
    stage = stage_of(derived, parked)
    if stage is None:
        return None
    ev = Evidence(stage)
    epic_docs = epic_docs if task.get("epic_id") is not None else []
    wanted = ["tracker"]
    if stage != "backlog":
        if task.get("type") != "bug" or BUG_NEEDS_DESIGN:
            wanted.append("design")
        wanted.append("plan")
    if stage == "in_progress":
        wanted.append("agent")
    if stage == "review":
        kind = work_kind(task, items)
        wanted.append({"code": "pr", "other": "artifact"}.get(kind, "pr_or_artifact"))
    before = since is not None and (task.get("created_at") or 0) < since

    def check(rule, hit, ref=None, src=None):
        c = {"rule": rule, "ok": hit}
        if hit:
            c["ref"] = ref
            if src:
                c["from"] = src
        ev.checks.append(c)
        if not hit:
            ev.missing.append(rule)

    for rule in wanted:
        if rule == "tracker" and not has_repo:
            ev.exempt.append({"rule": rule, "why": "no_repo"})
        elif rule in _DURABLE and before:
            ev.exempt.append({"rule": rule, "why": "before_rules"})
        elif rule == "agent" and (task.get("owner") or "").startswith("human:"):
            ev.exempt.append({"rule": rule, "why": "owner_work"})
        elif rule == "tracker":
            i = _tracker(items)
            check(rule, i is not None, i and _ref(i))
        elif rule in ("design", "plan"):
            d, src = _doc(rule, docs, epic_docs)
            check(rule, d is not None, d and d["ref"], src)
        elif rule == "agent":
            i = next((i for i in _counted(items) if _is_agent(i)), None)
            check(rule, i is not None, i and _ref(i))
        elif rule == "pr":
            i = _pr(items)
            check(rule, i is not None, i and _ref(i))
        else:  # artifact, pr_or_artifact: only the task's own artifact (an unknown kind has no pull request)
            d, src = _doc("artifact", docs, [], epic_counts=False)
            check(rule, d is not None, d and d["ref"], src)
    return ev
