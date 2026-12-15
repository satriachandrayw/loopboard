"""Connector contract: read-only sources producing Items for POST /api/ingest."""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

ABILITIES = ("read",)

# v1a.4: a title starting with "[DEMO-E5] " names the epic the item belongs to; tasks design:
# "[DEMO-12] " names the task. Only the leading position counts.
KEY_PREFIX = re.compile(r"^\s*\[([A-Z][A-Z0-9]{1,9}-(?:E[0-9]+|[0-9]+))\]\s*(.+)$")


def split_key_prefix(title: str) -> tuple[str | None, str | None, str]:
    """Return (epic_key, task_key, title without the prefix); (None, None, title) when the title does
    not start with a well-formed [EPIC-KEY] or [TASK-KEY]."""
    m = KEY_PREFIX.match(title)
    if not m:
        return None, None, title
    key, rest = m.group(1), m.group(2)
    return (key, None, rest) if "-E" in key else (None, key, rest)


LABELS_MAX = 20
LABEL_MAX = 50
BODY_MAX = 16000  # the Worker's limit on an item's `body`
PROGRESS_MAX = 5  # the Worker takes at most 5 progress lines per item


def progress_line(ref: str, at: str, by: str, kind: str, text: str | None) -> dict | None:
    """One progress line as the Worker takes it; None when the text is empty (the plain-line rule left nothing)."""
    if not text:
        return None
    return {"ref": ref[:80], "at": at, "by": (by or "agent")[:64], "kind": kind, "text": text}


def newest_lines(lines) -> list[dict]:
    """At most PROGRESS_MAX lines, newest first, one per ref (the first seen wins)."""
    out: dict[str, dict] = {}
    for ln in sorted((x for x in lines if x), key=lambda x: x["at"], reverse=True):
        out.setdefault(ln["ref"], ln)
    return list(out.values())[:PROGRESS_MAX]


BEAT_NOTE_MAX = 120  # the Worker's limit on an item's `beat_note`


def cut(text, n: int) -> str | None:
    """Stripped text cut to n characters at a word boundary, ending in `…` when cut; None when empty."""
    s = text.strip() if isinstance(text, str) else ""
    if len(s) > n:
        head = s[:n - 1]
        s = (head.rsplit(" ", 1)[0] if " " in head else head).rstrip(" ,;:-") + "…"
    return s or None


def clean_body(text) -> str:
    """A source body as the Worker takes it: a string (empty when the source has none), cut to BODY_MAX."""
    return (text if isinstance(text, str) else "")[:BODY_MAX]


def clean_labels(names) -> list[str]:
    """Label names as the Worker takes them: stripped, non-empty, at most 50 characters, no repeats, at most 20."""
    out: list[str] = []
    for n in names or ():
        n = (n or "").strip()[:LABEL_MAX] if isinstance(n, str) else ""
        if n and n not in out:
            out.append(n)
    return out[:LABELS_MAX]


def split_epic_prefix(title: str) -> tuple[str | None, str]:
    """Epic prefix only: (epic_key, rest), or (None, title) for anything else (a task prefix too)."""
    epic, _, rest = split_key_prefix(title)
    return (epic, rest) if epic else (None, title)


class SourceError(RuntimeError):
    """The source could not be read or returned unusable data."""


class ConfigError(RuntimeError):
    """Configuration or token is missing or invalid."""


class IngestRejected(RuntimeError):
    def __init__(self, status: int, message: str = ""):
        super().__init__(f"ingest rejected ({status}): {message}" if message else f"ingest rejected ({status})")
        self.status = status


@dataclass
class Item:
    source: str
    external_id: str
    title: str
    url: str | None
    status_category: str
    raw_status: str
    owner: str | None
    waiting_on: str | None
    blocked_reason: str | None
    next_step: str | None
    project_key: str | None
    epic_key: str | None
    last_activity_at: str
    merged_at: str | None = None
    live_at: str | None = None
    task_key: str | None = None
    # Ask fields (asks connector). Omitted from the payload when None, so other connectors' payloads
    # are unchanged and still accepted by a Worker that predates them.
    question: str | None = None
    answer_how: str | None = None
    reply_code: str | None = None
    decision: dict | None = None
    # Own-task fields (Orca connector), omitted when None like the ask fields.
    own_task: bool | None = None
    task_description: str | None = None
    task_done_when: str | None = None
    claims: list[str] | None = None
    decision_codes: list[str] | None = None
    # The source's own ids for the work (Paperclip identifiers), refs of the task made for it.
    task_refs: list[str] | None = None
    # Filing hints (GitHub PRs with `filing_hints`): the head branch and the issue numbers the body closes.
    branch: str | None = None
    closes: list[int] | None = None
    # The source's labels (GitHub, with `labels = true`): the Worker's change type rules read them.
    labels: list[str] | None = None
    # The source's own text (GitHub issue and Kanban card bodies, with `send_body = true`): the Worker reads
    # the task's goal, description and done when from it (docs/design-source-text.md).
    body: str | None = None
    # The runner's newest progress lines (Orca and Kanban, with `send_progress = true`), newest first, at most 5:
    # `{ref, at, by, kind, text}` (docs/design-task-page-f.md, Part A).
    progress: list[dict] | None = None
    # The agent run's newest heartbeat and its short note (Orca, Kanban, with `send_beat = true`;
    # docs/design-task-page-f.md § The heartbeat marker).
    beat_at: str | None = None
    beat_note: str | None = None

    def to_payload(self) -> dict:
        d = asdict(self)
        d.pop("source")
        for k in ("epic_key", "task_key", "question", "answer_how", "reply_code", "decision", "own_task",
                  "task_description", "task_done_when", "claims", "decision_codes", "task_refs", "branch",
                  "closes", "labels", "body", "progress", "beat_at", "beat_note"):
            if d[k] is None:
                del d[k]
        return d
