"""An epic's stage and waiting-on, worked out from its tasks and their linked work (GitHub issue #47), the way its
Next step is (next_step.py), so neither needs a person or a weekly job to keep it true.

Stage, for an epic that is not done or canceled: it says what the board column says, only finer (loopboard#69).
1. idea, spec and plan stay as set by hand while the epic has no linked work (the live links of its open and
   finished tasks, except asks and tracker issues that have not started: they say what is wanted, not that it is
   being built), and so does any stage while the epic has no open task and no work;
2. else build, unless the column is Review: a task is running or still to do. A question to the owner is one too;
3. in Review, ship when every piece of work is live or done and so is the work of every open task;
4. else review: a piece is handed over (an open pull request, a card in review), merged but not live, or a task
   waits for a human to confirm it.

Waiting-on, for an epic that is not done or canceled: whoever holds its next step.
1. the epic's own question (set by hand, waiting on the owner): the owner;
2. else the holder of the task the epic's Next step names: the owner for an ask on him, else the task in progress
   that moved last, else the waiting task that goes on first, else the first task to do;
3. else the holder of the review task that moved last;
4. else (nothing open) the waiter set by hand.
A task's holder is its `waiting_on`; when that names a source (a runner reporting itself) and one of its running
links is owned by an agent, that agent.

The stored `epics.stage` and `epics.waiting_on` stay in the table and are written as before; the reads show these.
"""
from . import kinds
from .derive import OPEN_STATUSES as OPEN_TASK, effective_category, live_links
from .next_step import _moved, epic_next

NOT_STARTED = ("backlog", "todo")
SHUT = ("done", "canceled")
EARLY = ("idea", "spec", "plan")
OWN_WAIT = ("epic", "set")  # a wait that is the epic's own (hand-set), not one taken from its tasks


def _human(w) -> bool:
    return bool(w) and w.startswith("human:")


def _is_work(i: dict) -> bool:
    if kinds.is_(i, "question"):
        return False
    # A request is work once started (or closed); before, it only says what is wanted.
    return not kinds.is_(i, "request") or effective_category(i) not in NOT_STARTED


def work_links(rows: list[dict]) -> list[dict]:
    """The linked work of an epic's load_tasks rows: live links of tasks that are not canceled, minus asks and
    tracker issues that have not started."""
    return [i for r in rows if r["derived"].status != "canceled" for i in live_links(r["items"]) if _is_work(i)]


def _state(i: dict) -> str:
    if i.get("merged_at"):
        return "done" if i.get("live_at") else "merged"
    return effective_category(i)


def epic_stage(epic: dict, rows: list[dict], column: str) -> str:
    """The stage the pages show (module docstring)."""
    work = work_links(rows)
    opened = [r for r in rows if r["derived"].status in OPEN_TASK and not r["derived"].optional]
    if column in SHUT or not work and (epic["stage"] in EARLY or not opened):
        return epic["stage"]
    if column != "review":
        return "build"
    live = all(_state(i) == "done" for i in work) and all(_has_live_work(r) for r in opened)
    return "ship" if live else "review"


def _has_live_work(row: dict) -> bool:
    return any(_is_work(i) and _state(i) == "done" for i in live_links(row["items"]))


def holder(row: dict) -> str | None:
    """Who holds a task's next step: its waiter, or the agent owning a running link when the waiter is a source."""
    w = row["task"]["waiting_on"]
    if w and not w.startswith("source:"):
        return w
    running = [i for i in live_links(row["items"]) if effective_category(i) == "in_progress"
               and (i.get("owner") or "").startswith("agent:")]
    if running:
        return max(running, key=lambda i: (i["last_activity_at"], i["id"]))["owner"]
    return w


def _asker(row: dict) -> str | None:
    """The owner an asking task waits on: the task's own waiter, else the waiter of a link that asks him."""
    return next((w for w in [row["task"]["waiting_on"]] + [i.get("waiting_on") for i in live_links(row["items"])]
                 if _human(w)), None)


def epic_waiting(epic: dict, rows: list[dict], column: str) -> tuple[str | None, str]:
    """`(waiting_on, from)`; `from` is `epic` (its own question), `ask`, `work` or `set` (module docstring)."""
    stored = epic["waiting_on"]
    if column in SHUT:
        return stored, "set"
    if _human(stored) and epic.get("question"):
        return stored, "epic"
    nxt = epic_next(rows)
    if nxt:
        row = next(r for r in rows if r["task"]["key"] == nxt["task_key"])
        if nxt["kind"] == "ask":
            return _asker(row) or holder(row), "ask"
        return holder(row), "work"
    review = [r for r in rows if r["derived"].status == "review"]
    if review:
        return holder(max(review, key=lambda r: (_moved(r), r["task"]["id"]))), "work"
    return stored, "set"


def epic_state(epic: dict, rows: list[dict], column: str) -> dict:
    """`{stage, waiting_on, waiting_from}` of an epic (its load_tasks rows, its derived board column)."""
    w, frm = epic_waiting(epic, rows, column)
    return {"stage": epic_stage(epic, rows, column), "waiting_on": w, "waiting_from": frm}
