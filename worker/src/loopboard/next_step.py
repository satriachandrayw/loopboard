"""An epic's next step, worked out from its tasks (issue #10), so it cannot go stale the way a hand-written line does:

1. the oldest ask waiting on the human: the asks the "needs your input" label lists (derive.task_asks), the task
   that has waited longest first;
2. else the task in progress that moved last;
3. else the first task to do, in the epic's task order;
4. else nothing: the pages show no Next step line.

The epic's stored `next_step` (written by agents and the daily triage) stays in the API, but this decides what the
epic page and the task page show.
"""
from .derive import effective_category, live_links, moved_at
from .waits import task_wait

_NO_WORDS = (" needs your input",)  # derive._input_text's fallback: only a source id, nothing to read


def _moved(row) -> int:
    """When the task last moved: itself or any of its live links (reads.task_activity)."""
    return moved_at(row["task"], live_links(row["items"]))


def _waiting_since(row) -> int:
    """When the task started its current wait: the newest of itself and its open live links
    (reads.task_waiting_since); the smallest is the ask that has waited longest."""
    links = [i for i in live_links(row["items"]) if effective_category(i) not in ("done", "canceled")]
    return moved_at(row["task"], links)


def _title(task) -> str:
    return (task.get("goal") or "").strip() or task["summary"]


def _ask(a: dict) -> dict:
    text = a.get("text")
    if a["kind"] == "input" and (not text or text.endswith(_NO_WORDS) or text.startswith("What should card ")):
        text = None  # the item has no question of its own; the line names the task instead
    return {"kind": a["kind"], "text": text, "url": a.get("url"), "ref": a.get("ref"), "source": a.get("source")}


def epic_next(rows: list[dict], *, skip_sent: bool = False, now: int | None = None) -> dict | None:
    """`{kind: ask|in_progress|todo, task_key, title, ask}` for an epic's load_tasks rows (in the epic's task order),
    or None. `title` is the task's goal, else its summary; `ask` is set for kind `ask` only. `skip_sent` (the Next
    step the pages show, loopboard#57): a task whose Merge, Close or Send back is still with its agent asks nothing
    more, since the owner answered its review (rows loaded `with_notes` carry `pending_flight`). The derived epic
    waiter (epic_state) leaves it off, so the stored and the shown waiter stay one rule. `now` (the pages): a task that
    only waits also carries its `wait` (waits.task_wait, loopboard#133)."""
    rows = [r for r in rows if not r["derived"].optional]  # a question he may leave is nobody's next step
    asking = [r for r in rows if r["derived"].asks and not (skip_sent and r["task"].get("pending_flight"))]
    if asking:
        r = min(asking, key=lambda r: (_waiting_since(r), r["task"]["id"]))
        return {"kind": "ask", "task_key": r["task"]["key"], "title": _title(r["task"]),
                "ask": _ask(r["derived"].asks[0])}
    running = [r for r in rows if r["derived"].status == "in_progress"]
    if running:
        r = max(running, key=lambda r: (_moved(r), r["task"]["id"]))
        wait = task_wait(r["items"], now) if now is not None else None
        return {"kind": "in_progress", "task_key": r["task"]["key"], "title": _title(r["task"]), "ask": None,
                **({"wait": wait} if wait else {})}
    todo = [r for r in rows if r["derived"].status == "todo"]
    if todo:
        r = todo[0]
        return {"kind": "todo", "task_key": r["task"]["key"], "title": _title(r["task"]), "ask": None}
    return None
