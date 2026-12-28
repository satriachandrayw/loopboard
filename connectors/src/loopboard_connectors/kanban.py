"""Hermes Kanban connector (read-only). Free text is read only behind a switch: the card body with `send_body`
(docs/design-source-text.md), for the task's goal, description and done when; with `send_progress` and
`events_db` (docs/design-task-page-f.md, Part A), the card's comments, the `summary` of its `completed` and
`review_requested` events and the `reason` of its `blocked` events, each cut to one plain line
(`plainline.plain_line`). With `send_beat` (§ The heartbeat marker), each card's newest `heartbeat` event as its beat,
and for a running card the newest heartbeat note of its current run, cut to one plain line of at most 120 characters.
The `result` column and every other payload are never read."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import routing
from .contract import BEAT_NOTE_MAX, Item, SourceError, card_body, cut, earlier_lines, newest_lines, progress_line, rounds, split_key_prefix
from .plainline import plain_line
from .runs import Skips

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


# A block reason that is a bare code (`initial_status`), not a sentence a person wrote.
_CODE = re.compile(r"[a-z0-9_]+")
# Comments by the Hermes profile named `default` are Hermes's own.
_AUTHORS = {"default": "hermes"}


def card_lines(task: dict, show: dict) -> list[tuple[str, int, int, dict]]:
    """Every line of the card, oldest first, each `(table, row id, written at, line)`: comments (`comment:<id>`, by the author),
    `completed` and `review_requested` summaries (`event:<id>`, kind result) and `blocked` reasons (`event:<id>`, kind
    blocked), by the assignee.

    Times are to the second, so within one the rows' own order counts (GitHub issue #94). Comments and events are numbered
    apart, but Kanban writes a `commented` event with each comment, and that one's number places it among the events. When
    the two do not pair up, a comment goes before the events of its second: an agent comments, then closes."""
    assignee = task.get("assignee") if isinstance(task.get("assignee"), str) and task.get("assignee") else "kanban"
    comments = sorted(show.get("comments") or (), key=lambda c: c["id"])
    events = sorted((e for e in show.get("events") or () if e.get("id") is not None), key=lambda e: e["id"])
    said = [e["id"] for e in events if e.get("kind") == "commented"]
    places = said if len(said) == len(comments) else [0] * len(comments)
    rows = []
    for c, place in zip(comments, places):
        author = c.get("author") or "kanban"
        line = progress_line(f"comment:{c['id']}", _iso(c["created_at"]), _AUTHORS.get(author, author), "comment", plain_line(c.get("body")))
        rows.append((int(c["created_at"]), place, c["id"], "comment", line))
    for e in events:
        p = e.get("payload") or {}
        if e.get("kind") in ("completed", "review_requested") and isinstance(p.get("summary"), str):
            kind, text = "result", p["summary"]
        elif e.get("kind") == "blocked" and isinstance(p.get("reason"), str) and not _CODE.fullmatch(p["reason"]):
            kind, text = "blocked", p["reason"]
        else:
            continue
        line = progress_line(f"event:{e['id']}", _iso(e["created_at"]), assignee, kind, plain_line(text))
        rows.append((int(e["created_at"]), e["id"], e["id"], "event", line))
    return [(table, n, at, line) for at, _, n, table, line in sorted(rows, key=lambda r: r[:3]) if line]


def beat_of(task: dict, events: list) -> tuple[str | None, str | None]:
    """(beat_at, beat_note): the card's newest `heartbeat` event, and for a running card the newest note a heartbeat
    of its current run carried (the run starts at its newest `claimed` event), as one plain line; (None, None) for a
    card that never beat. A card that ran before keeps its last beat, so the task can say when it stopped."""
    beats = [e for e in events if e.get("kind") == "heartbeat"]
    if not beats:
        return None, None
    newest = max(beats, key=lambda e: e["created_at"])
    note = None
    if task.get("status") == "running":
        start = max((e["created_at"] for e in events if e.get("kind") == "claimed"), default=None)
        noted = [e for e in beats if (start is None or e["created_at"] >= start)
                 and isinstance((e.get("payload") or {}).get("note"), str)]
        if noted:
            note = cut(plain_line(max(noted, key=lambda e: e["created_at"])["payload"]["note"]), BEAT_NOTE_MAX)
    return _iso(newest["created_at"]), note


def map_task(task: dict, show: dict, *, human: str, tenants: dict[str, str],
             route: routing.Route = routing.identity, send_body: bool = False,
             send_beat: bool = False, send_wait: bool = False) -> Item:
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
    beat_at, beat_note = beat_of(task, events) if send_beat else (None, None)
    return Item(
        source="kanban", external_id=str(_need(task, "id")), title=title[:300], url=None,
        status_category=category, raw_status=status,
        owner=agent, waiting_on=waiting, blocked_reason=reason, next_step=None,
        project_key=project, epic_key=epic_key, task_key=task_key,
        last_activity_at=_iso(max(stamps)),
        body=card_body(task.get("body")) if send_body else None,
        beat_at=beat_at, beat_note=beat_note,
        wait=_wait(task) if send_wait and status == "scheduled" else None,
    )


def _wait(task: dict) -> dict:
    """A scheduled card's wake (`scheduled_until`, epoch seconds; GitHub issue #7): nothing booked when unset."""
    until = task.get("scheduled_until")
    ok = isinstance(until, (int, float)) and not isinstance(until, bool)
    return {"until": _iso(until) if ok else None, "event": None}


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


# Payload is selected only for blocked events (and heartbeats with send_beat); every other event's payload stays
# in the DB.
_EVENTS_SQL = (
    "SELECT task_id, kind, CASE WHEN kind = 'blocked' THEN payload END, created_at "
    "FROM task_events WHERE task_id IN (SELECT value FROM json_each(?))"
)
_BEAT_SQL = _EVENTS_SQL.replace("kind = 'blocked'", "kind IN ('blocked', 'heartbeat')")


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


def _beat_payload(raw) -> dict:
    """Only a heartbeat's `note` is kept; a malformed payload loses its note, never the run."""
    try:
        note = json.loads(raw).get("note") if raw else None
    except (ValueError, TypeError, AttributeError):
        note = None
    return {"note": note} if isinstance(note, str) else {}


# With send_progress: the same events plus the payload of result and block events, and the cards' comments, in
# the same one query. Heartbeats (unless send_beat), results and every other payload stay in the DB.
_PROGRESS_SQL = (
    "SELECT 'e', task_id, kind, CASE WHEN kind IN ('blocked', 'completed', 'review_requested') THEN payload END, "
    "created_at, id, NULL, NULL FROM task_events WHERE task_id IN (SELECT value FROM json_each(?)) "
    "UNION ALL SELECT 'c', task_id, NULL, NULL, created_at, id, author, body FROM task_comments "
    "WHERE CAST(task_id AS TEXT) IN (SELECT CAST(value AS TEXT) FROM json_each(?))"
)
_PROGRESS_BEAT_SQL = _PROGRESS_SQL.replace("'review_requested')", "'review_requested', 'heartbeat')")


def _progress_payload(kind, raw) -> dict:
    """A result's `summary`, a block's `kind` and `reason`, or a heartbeat's `note`; nothing else is kept."""
    if kind == "heartbeat":
        return _beat_payload(raw)
    if kind == "blocked":
        out = _blocked_payload(raw)
        try:
            reason = json.loads(raw).get("reason") if raw else None
        except (ValueError, TypeError, AttributeError):
            reason = None
        return {**out, **({"reason": reason} if isinstance(reason, str) else {})}
    try:
        summary = json.loads(raw).get("summary") if raw else None
    except (ValueError, TypeError, AttributeError):
        summary = None  # a malformed result payload loses its line, never the run
    return {"summary": summary} if isinstance(summary, str) else {}


def read_events(path, task_ids: list, *, progress: bool = False, beat: bool = False) -> dict[str, dict]:
    """Every listed task's events in one read-only query, keyed by str(task id), in the
    `{"events": [...]}` shape `hermes kanban show --json` returns. With `progress`, the same query also
    returns each event's id, the result and block texts, and the task's `comments`; with `beat`, each
    heartbeat's note. A task with an event that cannot be read carries the reason in `unreadable`."""
    if progress:
        return _read_progress(path, task_ids, beat=beat)
    conn = open_events_db(path)
    try:
        rows = conn.execute(_BEAT_SQL if beat else _EVENTS_SQL, (json.dumps(task_ids),)).fetchall()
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
        show = shows.setdefault(str(task_id), {"events": []})
        try:
            show["events"].append({"kind": kind,
                                   "payload": _blocked_payload(payload) if kind == "blocked"
                                   else _beat_payload(payload) if kind == "heartbeat" else {},
                                   "created_at": created_at})
        except SourceError as e:
            show["unreadable"] = str(e)
    return shows


def _read_progress(path, task_ids: list, *, beat: bool = False) -> dict[str, dict]:
    conn = open_events_db(path)
    ids = json.dumps(task_ids)
    try:
        rows = conn.execute(_PROGRESS_BEAT_SQL if beat else _PROGRESS_SQL, (ids, ids)).fetchall()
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
    shows: dict[str, dict] = {str(t): {"events": [], "comments": []} for t in task_ids}
    for src, task_id, kind, payload, created_at, row_id, author, body in rows:
        show = shows.setdefault(str(task_id), {"events": [], "comments": []})
        if src == "c":
            show["comments"].append({"id": row_id, "author": author, "body": body, "created_at": created_at})
            continue
        try:
            show["events"].append({"id": row_id, "kind": kind, "payload": _progress_payload(kind, payload)
                                   if payload is not None or kind == "blocked" else {}, "created_at": created_at})
        except SourceError as e:
            show["unreadable"] = str(e)
    return shows


MARGIN = 3600  # seconds before the last good run from which a lost place is read again: the board stores a line once


@dataclass
class Read:
    """What one run read. The cache file keeps how far each card's lines were read, and that moves on only in `save`, once the
    board has them: a run that is cut off, or whose request is refused, reads them again."""
    items: list[Item] = field(default_factory=list)
    later: list[list[Item]] = field(default_factory=list)  # rounds to send after `items`: the same cards with their next lines
    cache: Path | None = None
    since: int | None = None  # a card without a place sends its lines from this time on; None: not known, nothing is kept
    before: dict = field(default_factory=dict)  # card id -> [its last comment, its last event] before this run
    after: dict = field(default_factory=dict)  # and after it

    def save(self, refused=()) -> None:
        """Write the cache, once the board took the run, except the cards in `refused`."""
        if self.cache is None or self.since is None:
            return
        cards = {i: self.before.get(i) if i in refused else at for i, at in self.after.items()}
        text = json.dumps({"since": self.since, "cards": {i: at for i, at in cards.items() if at}}, sort_keys=True)
        if not self.cache.exists() or self.cache.read_text(errors="replace") != text:
            tmp = self.cache.with_name(self.cache.name + ".tmp")
            tmp.write_text(text)
            os.replace(tmp, self.cache)


def _load_places(path) -> tuple[int | None, dict]:
    """(`since`, the places) of the cache file; (None, {}) when there is none or it cannot be read."""
    try:
        d = json.loads(Path(path).read_text())
        since = d["since"]
        places = {i: [int(c), int(e)] for i, (c, e) in d["cards"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, {}
    return (since, places) if isinstance(since, int) and not isinstance(since, bool) else (None, {})


def collect(run_cli: Callable[[list[str]], str], **options) -> list[Item]:
    """Every card with its newest lines (`read` for what a run really sends)."""
    return read(run_cli, **options).items


def read(run_cli: Callable[[list[str]], str], *, human: str, tenants: dict[str, str],
         board: str | None, events_db=None, route: routing.Route = routing.identity,
         send_body: bool = False, send_progress: bool = False, send_beat: bool = False,
         send_wait: bool = False, skips: Skips | None = None, cache=None, lines_since: int | None = None,
         last_good: Callable[[], tuple[bool, int | None]] | None = None) -> Read:
    """`route` may move a card to another project by its title (routing rules); `send_body` sends each
    card's body (already in the list output, no extra read); `send_beat` each card's newest heartbeat (from the
    events already read); `send_wait` a scheduled card's `scheduled_until` (in the list output, no extra read).
    A card that cannot be read is noted in `skips` and the others are returned.

    With `send_progress` a card sends every line written since the last run that arrived, in as many payloads as that takes
    (GitHub issue #92), and its newest 5 on every sync. `cache` keeps the places. Without one `last_good()` asks the board when
    the last good run was: `(it says, epoch seconds or None for never)`. A board that does not say (an older Worker) gets the
    newest 5 alone and no place is kept, so the next run asks again. `lines_since` (epoch seconds) sends every line written
    from then on once more: the way to bring back lost ones, never part of a normal run."""
    skips = Skips() if skips is None else skips
    base = ["hermes", "kanban"] + (["--board", board] if board else [])
    tasks = _parse(run_cli(base + ["list", "--archived", "--json"]))
    if not isinstance(tasks, list):
        raise SourceError("unexpected list shape")
    if send_progress and not events_db:
        raise SourceError("send_progress needs events_db")
    listed = []
    for n, t in enumerate(tasks, 1):
        try:
            listed.append((str(_need_value(t, "id")), t))
        except SourceError as e:
            skips.add(f"card {n} in the list", e)
    out = Read(cache=Path(cache) if cache and send_progress else None)
    if out.cache:
        out.since, out.before = _load_places(out.cache)
        if out.since is None and last_good is not None:
            says, at = last_good()
            out.since = None if not says else max(at - MARGIN, 0) if at else 0
    shows = read_events(events_db, [t["id"] for _, t in listed], progress=send_progress,
                        beat=send_beat) if events_db else None
    out.after = dict(out.before)  # a card that is not listed now keeps its place
    items, more = [], {}
    for tid, t in listed:
        if shows is not None:
            show = shows[tid]
        else:
            try:
                show = _parse(run_cli(base + ["show", tid, "--json"]))
            except SourceError as e:
                skips.failed_read(tid, e)
                continue
        try:
            if "unreadable" in show:
                raise SourceError(show["unreadable"])
            it = map_task(t, show, human=human, tenants=tenants, route=route, send_body=send_body,
                          send_beat=send_beat, send_wait=send_wait)
            if send_progress:
                lines = card_lines(t, show)
                it.progress = newest_lines([ln for *_, ln in reversed(lines)]) or None
                place = out.before.get(tid)

                def new(table, n, at) -> bool:
                    if lines_since is not None and at >= lines_since:
                        return True
                    return n > place[table == "event"] if place else out.since is not None and at >= out.since
                more[tid] = earlier_lines([ln for table, n, at, ln in lines if new(table, n, at)], it.progress)
                out.after[tid] = [max((r["id"] for r in show.get(k) or () if r.get("id") is not None), default=0) for k in ("comments", "events")]
            items.append(it)
        except (SourceError, KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError) as e:
            skips.add(tid, e)
    skips.require(len(items))
    # Oldest lines first: a card with more than one payload of them goes out with the first, and again in later rounds.
    out.items, out.later = rounds(items, more)
    return out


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
