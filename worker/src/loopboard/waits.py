"""Scheduled waits (GitHub issue #7, docs/design-waiting-label.md): what an open task waits on and when its next
check is, from the `wait_*` its Orca and Kanban links carry (the connectors send them with `send_wait`), and the
stalled rule that follows. Pure: it reads only the task's item rows the reads already load.

- booked: a link's next wake is in the future. Never stalled; the label says `next check <when>`.
- due: the newest wake passed at most WAKE_GRACE_SECONDS ago and nothing moved since. Not stalled yet: the check
  is running or about to.
- overdue: it passed longer ago and nothing moved since. Stalled: the label says `check was due <when>`.
- none: nothing booked (or the agent moved the item after its last wake and booked none). Today's clock decides.
"""
from __future__ import annotations

from . import kinds
from .derive import effective_category, live_links
from .heartbeat import _is_run

# A wake this long past with no activity since is overdue. Mirrored as WAKE_GRACE_SECONDS in web/src/waitLabel.ts
# (tests/test_waits.py::test_web_and_worker_share_the_grace).
WAKE_GRACE_SECONDS = 2 * 3600


def link_waits(i: dict) -> bool:
    """An open link that waits on its source and whose connector reported the wait (booked or not). The links line
    says `waiting` for it rather than `running` (reads.link_state, status.link_words)."""
    return (bool(i.get("wait_known")) and (i.get("waiting_on") or "").startswith("source:")
            and effective_category(i) not in ("done", "canceled"))


def _waits(items: list[dict]) -> list[dict]:
    """Open live links that wait on their source and whose connector reported the wait."""
    return [i for i in live_links(items) if link_waits(i)]


def _what(i: dict) -> str:
    return (i.get("next_step") or "").strip() or kinds.words(i).wait


def _who(i: dict) -> dict:
    """`{"agent"}`: whose item waits, so who goes on when the wake comes; empty when its source names no agent."""
    w = i.get("owner") or ""
    return {"agent": w.split(":", 1)[1]} if w.startswith("agent:") else {}


def task_wait(items: list[dict], now: int) -> dict | None:
    """`{"what", "until", "event", "state"}`, and `agent` (_who), of the task's scheduled wait, or None: no link reports one, or one of
    its agents runs (an Orca item set to Waiting while its own worker runs is the agent's work, not a wait).
    `until` and `event` are null when nothing is booked; `event` only goes with a booked wake."""
    if any(_is_run(i) for i in live_links(items)):
        return None
    ws = _waits(items)
    if not ws:
        return None
    future = [i for i in ws if i.get("wait_until") is not None and i["wait_until"] > now]
    if future:
        i = min(future, key=lambda i: (i["wait_until"], i.get("id") or 0))
        return {"what": _what(i), "until": i["wait_until"], "event": i.get("wait_event"), "state": "booked", **_who(i)}
    past = [i for i in ws if i.get("wait_until") is not None]
    if past:
        i = max(past, key=lambda i: (i["wait_until"], i.get("id") or 0))
        if i["last_activity_at"] <= i["wait_until"]:
            state = "due" if now - i["wait_until"] <= WAKE_GRACE_SECONDS else "overdue"
            return {"what": _what(i), "until": i["wait_until"], "event": None, "state": state, **_who(i)}
    else:
        i = max(ws, key=lambda i: (i["last_activity_at"], i.get("id") or 0))
    return {"what": _what(i), "until": None, "event": None, "state": "none", **_who(i)}


def wake_stalled(items: list[dict], now: int) -> bool | None:
    """The stalled flag a scheduled wait decides: False while a check is booked or just due, True once it is
    overdue, None (today's clock decides) when there is no wait or nothing is booked."""
    w = task_wait(items, now)
    if w is None or w["state"] == "none":
        return None
    return w["state"] == "overdue"
