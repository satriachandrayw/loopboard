"""The project status page's rules (docs/design-task-page-f.md, Part B), pure: which group an open task is in,
when work counts as forgotten, the week's update lines, the forgotten work per epic and the headline.

Every rule reads only what a load_tasks row holds plus the task's newest runner progress line (`line`:
`{at, by, text}` or None), so nothing on the page is made up."""
from . import kinds
from .derive import effective_category, live_links, moved_at
from .model import DAY
from .waits import link_waits, task_wait, wake_stalled

# Work with no real progress for longer than this is forgotten. web/src/status.ts mirrors it
# (tests/test_status.py::test_web_and_worker_share_forget_days).
FORGET_DAYS = 7
FORGET_SECONDS = FORGET_DAYS * DAY
UPDATE_LIMIT = 5
NOTHING_RUNNING_LIMIT = 3
MOVING = ("in_progress", "review")
GROUPS = ("you", "release", "forgotten", "waiting", "moving", "not_started")


def _merged_not_live(i: dict) -> bool:
    return bool(i.get("merged_at")) and not i.get("live_at")


def last_real_progress(task: dict, items: list[dict], line: dict | None) -> int:
    """The stalled clock (derive.moved_at), or the task's newest progress line when that is later. One clock for both
    (loopboard#68): only real work moves it (loopboard#64), so a field edit or filing an old issue into a new task is
    no progress, and a status change, an answer or a note is."""
    return max(moved_at(task, live_links(items)), line["at"] if line else 0)


def only_release(items: list[dict]) -> bool:
    """The task's only open work is merged and not live yet: it waits for the release, never forgotten."""
    links = live_links(items)
    merged = [i for i in links if _merged_not_live(i)]
    rest = [i for i in links if not _merged_not_live(i) and effective_category(i) not in ("done", "canceled")]
    return bool(merged) and not rest


def group(task: dict, items: list[dict], derived, line: dict | None, now: int, *, waits: bool) -> str:
    """`you`, `release`, `forgotten`, `waiting`, `moving` or `not_started`, first match wins. `waits` is the quiet board's
    waits_on_you (a question of its own is open for the owner). An issue nobody has started (`not_started`,
    loopboard#64) is never forgotten, however old: there is no work of its own that stopped (loopboard#68).
    Nor is a waiting task whose check is still booked or just due: it goes on by itself then (loopboard#134)."""
    if waits:
        return "you"
    if only_release(items):
        return "release"
    if task.get("not_started") or derived.optional:
        return "not_started"
    if derived.status == "waiting" and wake_stalled(items, now) is False:
        return "waiting"
    if now - last_real_progress(task, items, line) > FORGET_SECONDS:
        return "forgotten"
    if derived.status == "waiting":
        return "waiting"
    if derived.status in MOVING:
        return "moving"
    return "not_started"


def nothing_running(items: list[dict], derived, grp: str) -> bool:
    """Forgotten work that claims to be in progress with no agent seen working on it: only the owner can say
    whether it is still wanted."""
    if grp != "forgotten" or derived.status != "in_progress":
        return False
    return not any(kinds.seen_working(i) and effective_category(i) == "in_progress" for i in live_links(items))


_STATE = {"in_progress": "running", "review": "in review", "blocked": "blocked", "done": "done",
          "todo": "not started", "backlog": "not started", "canceled": "canceled"}


def link_words(i: dict) -> str:
    """A link's state in a few plain words: `PR #228 merged`, `issue #12 closed`, `Orca item running`."""
    cat = effective_category(i)
    n = kinds.number(i)
    if kinds.is_(i, "change"):
        if i.get("merged_at"):
            return f"PR {n} live" if i.get("live_at") else f"PR {n} merged"
        if cat == "done":
            return f"PR {n} closed"
        return f"PR {n} open as a draft" if cat == "in_progress" else f"PR {n} open"
    if kinds.is_(i, "request"):
        return f"issue {n} closed" if cat == "done" else f"issue {n} open"
    # A link with a reported scheduled wait (GitHub issue #7) waits rather than runs.
    state = "waiting" if cat == "in_progress" and link_waits(i) else _STATE.get(cat, cat)
    return f"{kinds.noun(i)} {state}"


def _update(r: dict, now: int) -> dict | None:
    """The task's update line for the week, or None when nothing of it moved in the window: its newest progress
    line when that is inside the window, else `<summary>: <link words>` of its newest moved link."""
    t, ln = r["task"], r["line"]
    if ln and now - ln["at"] <= FORGET_SECONDS:
        return {"key": t["key"], "text": ln["text"], "at": ln["at"], "by": ln["by"]}
    moved = [i for i in live_links(r["items"]) if now - (i["last_activity_at"] or 0) <= FORGET_SECONDS]
    if not moved:
        return None
    i = max(moved, key=lambda x: (x["last_activity_at"], x["id"]))
    return {"key": t["key"], "text": f"{t['summary']}: {link_words(i)}", "at": i["last_activity_at"], "by": None}


def update_lines(rows: list[dict], now: int, limit: int = UPDATE_LIMIT) -> tuple[list[dict], int]:
    """Moving tasks that moved in the window, and waiting ones with a line of their runner (their own list says the rest), one line each, newest first: the first `limit`, and how many more."""
    lines = [u for r in rows if r["group"] in ("moving", "waiting") and (u := _update(r, now)) is not None
             and (r["group"] == "moving" or u["by"])]
    lines.sort(key=lambda u: (-u["at"], u["key"]))
    return lines[:limit], max(0, len(lines) - limit)


def forgotten_by_epic(rows: list[dict], epics: dict[int, dict]) -> list[dict]:
    """One entry per epic holding forgotten tasks (`epic` None for tasks with no epic): the count, the oldest
    last move and the tasks oldest first. Most first, then the oldest first."""
    by: dict = {}
    for r in rows:
        if r["group"] == "forgotten":
            by.setdefault(r["task"]["epic_id"], []).append(r)
    out = []
    for eid, rs in by.items():
        rs.sort(key=lambda r: (r["last_at"], r["task"]["key"]))
        e = epics.get(eid) if eid is not None else None
        out.append({"epic": {"key": e["key"], "title": e["title"]} if e else None, "count": len(rs),
                    "oldest_at": rs[0]["last_at"],
                    "tasks": [{"key": r["task"]["key"], "summary": r["task"]["summary"], "last_at": r["last_at"]}
                              for r in rs]})
    out.sort(key=lambda g: (-g["count"], g["oldest_at"], g["epic"]["key"] if g["epic"] else ""))
    return out


def waiting_lines(rows: list[dict], epics: dict[int, dict], now: int) -> list[dict]:
    """The waiting tasks, what each waits for and until when (`wait`): an overdue check first, then those with nothing booked,
    which nothing wakes, then the next one to come."""
    out = [{"key": r["task"]["key"], "summary": r["task"]["summary"], "epic": epics.get(r["task"]["epic_id"]),
            "wait": task_wait(r["items"], now)} for r in rows if r["group"] == "waiting"]
    return sorted(out, key=lambda w: (("overdue", "none").index(s) if (s := w["wait"]["state"]) in ("overdue", "none") else 2, w["wait"]["until"] or 0, w["key"]))


def headline(counts: dict, forgotten: list[dict]) -> dict:
    """`moving`, `waiting`, `waits_on_you` and `forgotten` counts, and the epic with the most forgotten tasks (`key` and
    `title` None when that is the tasks with no epic; None when nothing is forgotten)."""
    top = None
    if forgotten:
        f = forgotten[0]
        top = {"key": f["epic"]["key"] if f["epic"] else None, "title": f["epic"]["title"] if f["epic"] else None,
               "count": f["count"]}
    return {"moving": counts.get("moving", 0), "waiting": counts.get("waiting", 0), "waits_on_you": counts.get("you", 0),
            "forgotten": counts.get("forgotten", 0), "top_epic": top}
