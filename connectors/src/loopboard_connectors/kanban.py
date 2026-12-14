"""Hermes Kanban connector (read-only). Free text (result, summaries, comments, payload.reason) is never
read; the card body is sent only with `send_body` (docs/design-source-text.md), for the task's goal,
description and done when."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from . import routing
from .contract import Item, SourceError, clean_body, split_key_prefix

CATEGORY = {
    "triage": "todo", "todo": "todo", "ready": "todo", "scheduled": "todo", "running": "in_progress",
    "review": "review", "blocked": "blocked", "done": "done", "archived": "canceled",
}


_NAME = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _iso(epoch) -> str:
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _need(d: dict, key: str):
    if not isinstance(d, dict) or key not in d:
        raise SourceError(f"missing field: {key}")
    return d[key]


def _need_value(d: dict, key: str):
    v = _need(d, key)
    if v is None:
        raise SourceError(f"missing field: {key}")
    return v


def _block_kind(events: list) -> str:
    newest = None
    for e in events:
        if e.get("kind") == "blocked" and (newest is None or e["created_at"] >= newest["created_at"]):
            newest = e
    payload = (newest or {}).get("payload") or {}
    return "needs_input" if payload.get("kind") == "needs_input" else "other"


def map_task(task: dict, show: dict, *, human: str, tenants: dict[str, str],
             route: routing.Route = routing.identity, send_body: bool = False) -> Item:
    status = _need(task, "status")
    if status not in CATEGORY:
        raise SourceError(f"unknown status: {status}")
    category = CATEGORY[status]
    assignee = task.get("assignee")
    agent = f"agent:{assignee}" if isinstance(assignee, str) and _NAME.fullmatch(assignee) else None
    events = _need(show, "events")
    reason = None
    if status in ("triage", "review"):
        waiting = f"human:{human}"
    elif status in ("todo", "ready"):
        waiting = agent or "source:kanban"
    elif status == "scheduled":
        waiting = "source:kanban"  # parked until a time or event; the Kanban waker un-parks it
    elif status == "running":
        waiting = agent or "source:kanban"
    elif status == "blocked":
        reason = _block_kind(events)
        waiting = f"human:{human}" if reason == "needs_input" else "source:kanban"
    else:
        waiting = None
    stamps = [task.get(k) for k in ("created_at", "started_at", "completed_at")]
    stamps = [s for s in stamps if s is not None]
    stamps += [e["created_at"] for e in events]
    if not stamps:
        raise SourceError("no timestamps")
    raw_title = str(_need_value(task, "title"))
    epic_key, task_key, title = split_key_prefix(raw_title)
    project = route(tenants.get(task.get("tenant")), texts=[raw_title])
    return Item(
        source="kanban", external_id=str(_need(task, "id")), title=title[:300], url=None,
        status_category=category, raw_status=status,
        owner=agent, waiting_on=waiting, blocked_reason=reason, next_step=None,
        project_key=project, epic_key=epic_key, task_key=task_key,
        last_activity_at=_iso(max(stamps)),
        body=clean_body(task.get("body")) if send_body else None,
    )


def _parse(text: str):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        raise SourceError("unparseable hermes output") from None


def open_events_db(path) -> sqlite3.Connection:
    """Open the Hermes Kanban SQLite file read-only. Any failure is a SourceError."""
    p = Path(path)
    if not p.is_file():
        raise SourceError("events_db not found")
    try:
        return sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        raise SourceError("events_db unreadable") from None


# Payload is selected only for blocked events; every other event's payload stays in the DB.
_EVENTS_SQL = (
    "SELECT task_id, kind, CASE WHEN kind = 'blocked' THEN payload END, created_at "
    "FROM task_events WHERE task_id IN (SELECT value FROM json_each(?))"
)


def _blocked_payload(raw) -> dict:
    """Only the payload's `kind` is kept, as `_block_kind` reads nothing else."""
    if raw is None:
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        raise SourceError("malformed blocked event payload") from None
    if not isinstance(payload, dict):
        raise SourceError("malformed blocked event payload")
    return {"kind": payload["kind"]} if "kind" in payload else {}


def read_events(path, task_ids: list) -> dict[str, dict]:
    """Every listed task's events in one read-only query, keyed by str(task id), in the
    `{"events": [...]}` shape `hermes kanban show --json` returns."""
    conn = open_events_db(path)
    try:
        rows = conn.execute(_EVENTS_SQL, (json.dumps(task_ids),)).fetchall()
    except sqlite3.OperationalError as e:
        msg = str(e)
        if msg.startswith("no such table") or msg.startswith("no such column"):
            raise SourceError("events_db schema mismatch") from None
        if "locked" in msg or "busy" in msg:
            raise SourceError("events_db locked") from None
        raise SourceError("events_db unreadable") from None
    except sqlite3.Error:
        raise SourceError("events_db unreadable") from None
    finally:
        conn.close()
    shows: dict[str, dict] = {str(t): {"events": []} for t in task_ids}
    for task_id, kind, payload, created_at in rows:
        event = {"kind": kind,
                 "payload": _blocked_payload(payload) if kind == "blocked" else {},
                 "created_at": created_at}
        shows.setdefault(str(task_id), {"events": []})["events"].append(event)
    return shows


def collect(run_cli: Callable[[list[str]], str], *, human: str, tenants: dict[str, str],
            board: str | None, events_db=None, route: routing.Route = routing.identity,
            send_body: bool = False) -> list[Item]:
    """`route` may move a card to another project by its title (routing rules); `send_body` sends each
    card's body (already in the list output, no extra read)."""
    base = ["hermes", "kanban"] + (["--board", board] if board else [])
    tasks = _parse(run_cli(base + ["list", "--archived", "--json"]))
    if not isinstance(tasks, list):
        raise SourceError("unexpected list shape")
    shows = read_events(events_db, [_need(t, "id") for t in tasks]) if events_db else None
    items = []
    for t in tasks:
        tid = _need(t, "id")
        if shows is not None:
            show = shows[str(tid)]
        else:
            show = _parse(run_cli(base + ["show", str(tid), "--json"]))
        try:
            items.append(map_task(t, show, human=human, tenants=tenants, route=route, send_body=send_body))
        except SourceError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError):
            raise SourceError(f"malformed data for task {tid}") from None
    return items


def _child_env(exclude=()) -> dict[str, str]:
    """Minimal environment for the hermes child: never Loopboard or GitHub tokens, including
    the configured token variables even when their names start with HERMES_."""
    return {k: v for k, v in os.environ.items()
            if (k in ("PATH", "HOME", "LANG") or k.startswith("HERMES_")) and k not in exclude}


def run_cli_subprocess(argv: list[str], *, exclude=()) -> str:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=_child_env(exclude))
    except (OSError, subprocess.SubprocessError) as e:
        raise SourceError(f"cannot run {argv[0]}") from None
    if p.returncode != 0:
        raise SourceError(f"{argv[0]} exited {p.returncode}")
    return p.stdout


def replay_runner(directory) -> Callable[[list[str]], str]:
    d = Path(directory)

    def run(argv: list[str]) -> str:
        i = 4 if argv[2:3] == ["--board"] else 2
        cmd = argv[i:i + 1]
        if cmd == ["show"] and len(argv) > i + 1:
            name = f"show-{argv[i + 1]}.json"
        elif cmd == ["list"]:
            name = "list.json"
        else:
            raise SourceError("unsupported command")
        try:
            return (d / name).read_text()
        except OSError:
            raise SourceError(f"missing replay file {name}") from None

    return run
