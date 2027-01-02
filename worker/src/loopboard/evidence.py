"""Lifecycle evidence (docs/design-lifecycle-evidence.md): the stage of an open task and the evidence it lacks.

Pure functions over data the reads already load (derived status, parked flag, linked items) and the task's and
its epic's doc links. Evidence is only ever shown: nothing here refuses, delays or sends anything."""
from dataclasses import dataclass, field

from . import kinds
from .derive import TaskDerived

RULES = ("tracker", "design_or_plan", "agent", "pr", "artifact")
STAGES = ("backlog", "ready", "in_progress", "review")
LABELS = {
    "tracker": "No tracker issue linked",
    "design_or_plan": "No design or plan note linked",
    "agent": "No agent linked to the running work",
    "pr": "No pull request linked",
    "artifact": "No artifact linked",
    "pr_or_artifact": "No pull request or artifact linked",
    "owner_work": "Done by the owner: no agent needed",
    "no_repo": "This project has no repo: no tracker issue needed",
    "before_rules": "Created before the evidence rules",
    "no_epic": "Fits no epic: no design or plan needed",
    "collection": "Its epic is a collection of small fixes: no design or plan needed",
    "tracker_blocked": "Its tracker issue is blocked: no agent needed",
}
OPEN = ("backlog", "todo", "in_progress", "blocked", "review")
# Q2 (b): any open record of work is the agent, a parked item and a blocked card included (kinds.agent_work).
# Q3 (b): the epic's design and plan count for its tasks. One of the two is enough, for every type (loopboard#107).
_DURABLE = ("tracker", "design_or_plan")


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
    """`backlog` (open and parked), `ready` (derived todo), `in_progress` (a waiting task too: it was
    started), `review`; None when done or canceled."""
    if derived.status in ("done", "canceled"):
        return None
    if parked:
        return "backlog"
    return {"todo": "ready", "in_progress": "in_progress", "waiting": "in_progress", "review": "review"}.get(derived.status)


def _ref(i: dict) -> str:
    return f"{i['source']}:{i['external_id']}"


def _counted(items):
    return [i for i in items if i.get("filing") != "ignored"]


def _tracker(items):
    return next((i for i in _counted(items) if kinds.is_(i, "request")), None)


def _tracker_blocked(items) -> bool:
    """Its open tracker issue is blocked; with several open ones, all of them."""
    open_ = [i for i in _counted(items) if kinds.is_(i, "request") and i["status_category"] in OPEN]
    return bool(open_) and all(i["status_category"] == "blocked" for i in open_)


def _is_agent(i: dict) -> bool:
    return kinds.agent_work(i) and i["status_category"] in OPEN


def _pr(items):
    return next((i for i in _counted(items) if kinds.is_(i, "change") and i["status_category"] != "canceled"),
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


def _needs_no_doc(task: dict) -> str | None:
    """Why a task needs no design or plan: someone said that it fits no epic, or its epic says that it is a collection."""
    if task.get("epic_id") is None:
        return "no_epic" if task.get("no_epic") == 1 else None
    return "collection" if task.get("epic_collection") == 1 else None


def work_kind(task: dict, items: list[dict]) -> str | None:
    """`code`, `other`, or None (unknown): the stored kind, else `code` when the task has a pull request link."""
    if task.get("work_kind"):
        return task["work_kind"]
    return "code" if any(kinds.is_(i, "change") for i in _counted(items)) else None


def task_evidence(task: dict, items: list[dict], derived: TaskDerived, *, parked: bool, docs: list[dict],
                  epic_docs: list[dict], has_repo: bool, since: int | None) -> Evidence | None:
    """The evidence of an open task at its stage, or None for a decision task (a question for the owner) and
    a done or canceled one. Durable rules (tracker, design_or_plan) carry forward to later stages; live rules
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
        wanted.append("design_or_plan")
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
        elif rule == "design_or_plan":
            d, src = _doc("design", docs, epic_docs)
            if d is None:
                d, src = _doc("plan", docs, epic_docs)
            if d is None and (why := _needs_no_doc(task)):
                ev.exempt.append({"rule": rule, "why": why})
            else:
                check(rule, d is not None, d and d["ref"], src)
        elif rule == "agent":
            i = next((i for i in _counted(items) if _is_agent(i)), None)
            if i is None and _tracker_blocked(items):
                ev.exempt.append({"rule": rule, "why": "tracker_blocked"})
            else:
                check(rule, i is not None, i and _ref(i))
        elif rule == "pr":
            i = _pr(items)
            check(rule, i is not None, i and _ref(i))
        else:  # artifact, pr_or_artifact: only the task's own artifact (an unknown kind has no pull request)
            d, src = _doc("artifact", docs, [], epic_counts=False)
            check(rule, d is not None, d and d["ref"], src)
    return ev
