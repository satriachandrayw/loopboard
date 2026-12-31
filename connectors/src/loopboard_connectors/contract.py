"""Connector contract: read-only sources producing Items for POST /api/ingest."""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict, replace

ABILITIES = ("read",)

# v1a.4: a title starting with "[DEMO-E5] " names the epic the item belongs to; tasks design:
# "[DEMO-12] " names the task. Only the leading position counts; what follows may have line breaks (GitHub issue #95).
KEY_PREFIX = re.compile(r"^\s*\[([A-Z][A-Z0-9]{1,9}-(?:E[0-9]+|[0-9]+))\]\s*(.+)$", re.S)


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
PROGRESS_MAX = 5  # the newest lines of a runner that an item sends on every sync, and the most of them in one payload


def progress_line(ref: str, at: str, by: str, kind: str, text: str | None) -> dict | None:
    """One progress line as the Worker takes it; None when the text is empty (the plain-line rule left nothing)."""
    if not text:
        return None
    return {"ref": ref[:80], "at": at, "by": (by or "agent")[:64], "kind": kind, "text": text}


def newest_lines(lines) -> list[dict]:
    """At most PROGRESS_MAX lines, newest first, one per ref (the first seen wins). `lines` is newest first within a second:
    times are to the second, so lines of the same one keep the order they are given in (GitHub issue #94)."""
    out: dict[str, dict] = {}
    for ln in sorted((x for x in lines if x), key=lambda x: x["at"], reverse=True):
        out.setdefault(ln["ref"], ln)
    return list(out.values())[:PROGRESS_MAX]


def earlier_lines(fresh: list[dict], newest: list[dict] | None, size: int = PROGRESS_MAX) -> list[list[dict]]:
    """The lines just read (`fresh`, oldest first) that have to go before the newest ones the item sends anyway, as payloads of
    at most `size` lines: the oldest payload first, the newest line first in each. That is every line up to the last one that
    is not among the newest: one that is, but is older than a line sent here, goes here too, or it would be stored after it."""
    there = {ln["ref"] for ln in newest or ()}
    upto = max((n for n, ln in enumerate(fresh, 1) if ln["ref"] not in there), default=0)
    return [fresh[i:min(i + size, upto)][::-1] for i in range(0, upto, size)]


def rounds(items: list, more: dict[str, list]) -> tuple[list, list[list]]:
    """(what a run sends, what it sends after that, round by round) so that every line arrives in order. `more`: external id ->
    the payloads of `earlier_lines`. Such an item goes out with the first of them and again with each next one, last its
    newest lines."""
    first, later = list(items), []
    for n, it in enumerate(first):
        if chunks := more.get(it.external_id):
            for at, lines in enumerate([*chunks[1:], it.progress]):
                if at == len(later):
                    later.append([])
                later[at].append(replace(it, progress=lines))
            first[n] = replace(it, progress=chunks[0])
    return first, later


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


_COMMENT = re.compile(r"<!--.*?-->", re.S)
_DETAILS = re.compile(r"<(/?)details\b[^>]*>", re.I)


def pr_body(text) -> str:
    """A pull request body as the Worker takes it, without the parts GitHub does not show at first: HTML comments
    (template hints, bot markers) and folded `<details>` blocks (a dependency bump's release notes, long logs).
    A block with no closing tag is kept."""
    s = _COMMENT.sub("", text) if isinstance(text, str) else ""
    out, at, depth, start = [], 0, 0, 0
    for m in _DETAILS.finditer(s):
        if not m.group(1):
            start = m.start() if depth == 0 else start
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                out.append(s[at:start])
                at = m.end()
    return clean_body("".join([*out, s[at:]]).strip())


# A note a runner or reviewer adds to a card after it was written (review rounds, resume and re-run notes,
# check fixes, rulings). Its section runs to the next heading of the same or a higher level. The same rule
# as RUN_NOTE in the Worker's source_text.py (a test keeps the two equal).
RUN_NOTE = (r"^(review round|review \d|round \d|send[- ]?back|fix round|resume|re-?run|check fix|"
            r"((owner|hermes|final|hermes final) )?rulings?\b)")
_RUN_NOTE = re.compile(RUN_NOTE, re.I)
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")


def card_body(text) -> str:
    """A card body as the Worker takes it. One longer than BODY_MAX first moves its run-note sections after
    the card's own text, so the cut drops old notes rather than the brief that sits under them."""
    text = text if isinstance(text, str) else ""
    if len(text) <= BODY_MAX:
        return text
    lines = text.split("\n")
    own: list[str] = []
    notes: list[str] = []
    note_level, fenced = None, False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        h = None if fenced else _HEADING.match(line)
        if h and (note_level is None or len(h.group(1)) <= note_level):
            name = re.sub(r"^[\W\d_]+", "", h.group(2))
            note_level = len(h.group(1)) if _RUN_NOTE.match(name) else None
        (notes if note_level is not None else own).append(line)
    if not notes:
        return text[:BODY_MAX]
    return ("\n".join(own).rstrip("\n") + "\n\n" + "\n".join(notes))[:BODY_MAX]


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
    def __init__(self, status: int, message: str = "", detail: str = ""):
        super().__init__(f"ingest rejected ({status}): {message}" if message else f"ingest rejected ({status})")
        self.status = status
        self.detail = detail  # what the server said is wrong with the request, when it said so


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
    # Other ids the same record may have had (an Orca item that changed bot, GitHub issue #90): the Worker goes on with
    # what it has under one of them.
    former_ids: list[str] | None = None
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
    # Codes the item's bot asked earlier, each with the chat that posted it: `[{code, chat}]` (Orca, GitHub #33).
    asked_codes: list[dict] | None = None
    # The Orca chat that is the item's own (no other item of its bot shares it; with `send_chat = true`,
    # LOOPBOARD-181): the Worker links a decision asked in that chat to the item's task.
    own_chat: str | None = None
    # The owner's answers given on the item to its coded questions (Orca, with `send_answers = true`; loopboard#58):
    # `[{code, text, at, by, ref}]`, oldest first. The Worker answers each open Hermes ask on the board.
    decision_answers: list[dict] | None = None
    # Questions asked on the item without a code (Orca, with `send_uncoded = true`; loopboard#108): `[{ref, chat, at, options,
    # open, answer}]`. The Worker joins each to the coded question asked in the same chat, at the same time, with the same choices.
    uncoded_asks: list[dict] | None = None
    # The source's own ids for the work (Paperclip identifiers), refs of the task made for it.
    task_refs: list[str] | None = None
    # Filing hints (GitHub PRs with `filing_hints`): the head branch and the issue numbers the body closes.
    branch: str | None = None
    closes: list[int] | None = None
    # The source's labels (GitHub, with `labels = true`): the Worker's change type rules read them.
    labels: list[str] | None = None
    # The source's own text (GitHub issue and pull request, Kanban card and Paperclip issue bodies, with
    # `send_body = true`): the Worker reads the task's goal, description and done when from it
    # (docs/design-source-text.md).
    body: str | None = None
    # Agent follow-ups (hermes-threads, GitHub issue #43): the row is a step an agent owes, placed by the Worker on
    # the task it is `about` (`<source>:<external_id>` refs), else on the task of the source's `standing` row.
    follow_up: bool | None = None
    about: list[str] | None = None
    standing: bool | None = None
    # The runner's newest progress lines (Orca and Kanban, with `send_progress = true`), newest first, at most 5:
    # `{ref, at, by, kind, text}` (docs/design-task-page-f.md, Part A).
    progress: list[dict] | None = None
    # The agent run's newest heartbeat and its short note (Orca, Kanban, with `send_beat = true`;
    # docs/design-task-page-f.md § The heartbeat marker).
    beat_at: str | None = None
    beat_note: str | None = None
    # True when the run has ended its turn and sits idle at its prompt (Orca `activity: idle`, with `send_beat`;
    # GitHub issue #26): the Worker reads it Not working, never Quiet. Sent only when true, and only with `beat_at`.
    beat_idle: bool | None = None
    # The scheduled wait of an item that waits on its source (Orca Waiting items, scheduled Kanban cards, with
    # `send_wait = true`; GitHub issue #7): `{"until": <ISO time> | None, "event": <short phrase> | None}`; an empty
    # wait (both None) says nothing is booked. Omitted when None, so other payloads are unchanged.
    wait: dict | None = None
    # The question cards pending on a Paperclip issue (with `questions = true`; loopboard#5): live state, so an empty
    # list says there are none and None (its read failed) leaves the board's as they are; and the cards sent before
    # that were settled since, with what was answered.
    cards: list[dict] | None = None
    settled_cards: list[dict] | None = None
    # What a merged GitHub pull request changes, from its file list (with `change_scope = true`; GitHub issue #46):
    # `docs`, `tests`, `docs_tests` or `code`. Omitted when None (unknown), so the Worker keeps today's rule.
    change_scope: str | None = None
    # Whether an open GitHub pull request can be merged now, or what it needs first (github.py, MERGE STATE).
    merge_state: str | None = None
    # How a GitHub pull request stands to its repo's release (with `not_live = true`; not_live.py): `{project, base,
    # opened_at, state, role, pull}`, without the parts that do not apply.
    release: dict | None = None

    def to_payload(self) -> dict:
        d = asdict(self)
        d.pop("source")
        for k in ("former_ids", "epic_key", "task_key", "question", "answer_how", "reply_code", "decision", "own_task",
                  "task_description", "task_done_when", "claims", "decision_codes", "asked_codes",
                  "own_chat", "decision_answers", "uncoded_asks", "task_refs", "branch",
                  "closes", "labels", "body", "progress", "beat_at", "beat_note", "beat_idle", "wait",
                  "follow_up", "about", "standing", "change_scope", "merge_state", "release", "cards", "settled_cards"):
            if d[k] is None:
                del d[k]
        return d
