"""The heartbeat (docs/design-task-page-f.md § The heartbeat marker, GitHub issues #7 and #9): whether an agent works
on a task now, from the beats its Kanban and Orca links carry (`items.beat_at`, `beat_note`; the connectors send
them with `send_beat = true`). It mirrors the Hermes Kanban rule: a running worker beats at least hourly, and a run
with no beat for over an hour has gone quiet. Pure: it reads only the task's item rows the reads already load."""
from __future__ import annotations

from .derive import live_links

# A run whose newest beat is at most this old is working; older (or none) is quiet. Mirrored as
# BEAT_FRESH_SECONDS in web/src/brief.ts (tests/test_heartbeat.py::test_web_and_worker_share_the_threshold).
BEAT_FRESH_SECONDS = 3600
# Only these sources run agents with a beat. Paperclip links have no beat source, so they never make a task
# Working or Quiet.
AGENT_SOURCES = ("kanban", "orca")


def _agent(item: dict) -> str | None:
    for w in (item.get("waiting_on"), item.get("owner")):
        if w and w.startswith("agent:"):
            return w.split(":", 1)[1]
    return None


def _is_run(item: dict) -> bool:
    """An active run: in progress, waiting on its agent, and not idle at its prompt. An Orca item parked on a timer or
    another source (`waiting`: in progress, waiting on `source:orca`) is not a run, and neither is a card blocked on
    the owner. Nor is an Orca worker that ended its turn and waits for input (`beat_idle`, GitHub issue #26): it reads
    Not working with its last beat, so Quiet stays for a worker that is gone or silent mid-step."""
    return (item["status_category"] == "in_progress" and (item.get("waiting_on") or "").startswith("agent:")
            and not item.get("beat_idle"))


def _is_idle(item: dict) -> bool:
    """A run idle at its prompt (`beat_idle`): still open, so a done or canceled record with a stale flag is not."""
    return item["status_category"] == "in_progress" and bool(item.get("beat_idle"))


def agent_state(items: list[dict], now: int) -> dict | None:
    """`{"state": "working", "agent", "beat_at", "note"}`, `{"state": "quiet" | "not_working", "agent", "beat_at"}`,
    or None. None when the task has no live Kanban or Orca link, and also when none of them carries a beat: with
    the connectors' `send_beat` off nothing is stored, and the task reads exactly as before the heartbeat.

    - working: an active run beat within BEAT_FRESH_SECONDS (the newest beat wins across runs);
    - quiet: an active run, but its newest beat is older (`beat_at` null when no run has beaten);
    - not_working: no active run (a run idle at its prompt is not active); `beat_at` is the newest beat of any
      agent link. It adds `"idle": true` when that newest beat is a run idle at its prompt (GitHub issue #27), so
      the note says idle rather than stopped; the key is absent otherwise."""
    links = [i for i in live_links(items) if i["source"] in AGENT_SOURCES]
    beats = [i for i in links if i.get("beat_at") is not None]
    if not beats:
        return None
    newest = max(beats, key=lambda i: i["beat_at"])
    runs = [i for i in links if _is_run(i)]
    beating = [i for i in runs if i.get("beat_at") is not None]
    top = max(beating, key=lambda i: i["beat_at"]) if beating else None
    if top is not None and top["beat_at"] >= now - BEAT_FRESH_SECONDS:
        return {"state": "working", "agent": _agent(top), "beat_at": top["beat_at"], "note": top.get("beat_note")}
    if runs:
        who = top or max(runs, key=lambda i: i["last_activity_at"])
        return {"state": "quiet", "agent": _agent(who), "beat_at": top["beat_at"] if top else None}
    out = {"state": "not_working", "agent": _agent(newest), "beat_at": newest["beat_at"]}
    return {**out, "idle": True} if _is_idle(newest) else out
