"""An epic's stage and waiting-on, worked out from its tasks and their linked work (GitHub issue #47), the way its
Next step is (next_step.py), so neither needs a person or a weekly job to keep it true.

Stage, for an epic that is not done or canceled and has linked work (the live links of its open and finished
tasks, except asks and tracker issues that have not started: they say what is wanted, not that it is being built):
1. build: any piece of work is still being built: running, queued, blocked, or a draft pull request;
2. else review: any piece is handed over for review (an open pull request, a card in review) or merged but not live;
3. else ship: every piece of work is live or done, and so is the work of every open task; an open task with no live
   work yet (no link, or only a tracker issue nobody started) keeps it at build. A task holding only an ask is a
   question, not a task to do.
With no linked work, idea, spec and plan (or any stage) stay as set by hand, except a hand-set ship while an open task
is still to do, which reads build.

Waiting-on, for an epic that is not done or canceled: whoever holds its next step.
1. the epic's own question (set by hand, waiting on the owner): the owner;
2. else the holder of the task the epic's Next step names: the owner for an ask on him, else the task in progress
   that moved last, else the first task to do;
3. else the holder of the review task that moved last;
4. else (nothing open) the waiter set by hand.
A task's holder is its `waiting_on`; when that names a source (a runner reporting itself) and one of its running
links is owned by an agent, that agent.

The stored `epics.stage` and `epics.waiting_on` stay in the table and are written as before; the reads show these.
"""
from .derive import effective_category, live_links
from .next_step import _moved, epic_next

ASK_SOURCES = ("asks", "hermes-asks")  # a question to the owner, never work
TRACKER_SOURCES = ("github-issues",)  # an issue is work once started (or closed); before, it only says what is wanted
NOT_STARTED = ("backlog", "todo")
SHUT = ("done", "canceled")
OPEN_TASK = ("todo", "in_progress", "review")
BUILDING = ("backlog", "todo", "in_progress", "blocked")
OWN_WAIT = ("epic", "set")  # a wait that is the epic's own (hand-set), not one taken from its tasks


def _human(w) -> bool:
    return bool(w) and w.startswith("human:")


def _is_work(i: dict) -> bool:
    if i["source"] in ASK_SOURCES:
        return False
    return i["source"] not in TRACKER_SOURCES or effective_category(i) not in NOT_STARTED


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
    if column in SHUT:
        return epic["stage"]
    if not work:  # set by hand, except that ship with a task still to do is not true
        return "build" if epic["stage"] == "ship" and any(_still_to_do(r) for r in rows) else epic["stage"]
    states = {_state(i) for i in work}
    if states & set(BUILDING):
        return "build"
    if states & {"review", "merged"}:
        return "review"
    return "build" if any(_still_to_do(r) for r in rows) else "ship"


def _still_to_do(row: dict) -> bool:
    """An open task with no live work yet (no link, or only tracker issues nobody started). A task that holds only an
    ask is a question to the owner, not work to build."""
    if row["derived"].status not in OPEN_TASK:
        return False
    links = live_links(row["items"])
    if links and all(i["source"] in ASK_SOURCES for i in links):
        return False
    return not any(_is_work(i) and _state(i) == "done" for i in links)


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
