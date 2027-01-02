"""Shared constants and timestamp parsing."""
import re
from datetime import datetime, timezone

CATEGORIES = ("backlog", "todo", "in_progress", "blocked", "review", "done", "canceled")
OPEN_CATEGORIES = ("backlog", "todo", "in_progress", "blocked", "review")
FILINGS = ("unfiled", "epic", "standalone", "ignored")
EPIC_MANUAL_COLUMNS = ("backlog", "todo", "canceled")
STAGES = ("idea", "spec", "plan", "build", "review", "ship")
DAY = 86400
DONE_HIDE_SECONDS = 7 * DAY
REVIEW_WARN_AT = 3
STALL_DEFAULT_HOURS = 24.0
# Tasks without live links (planned work) stall after the `planned` pseudo-source threshold.
PLANNED_SOURCE = "planned"
PLANNED_STALL_HOURS = 168.0
TASK_TYPES = ("task", "bug")
# What a task delivers: code (reviewed as a pull request) or other work (an artifact doc link).
WORK_KINDS = ("code", "other")
# The kind of change a task or epic makes (docs/design-filing-format.md); not `type` and not `work_kind`.
CHANGE_TYPES = ("enhancement", "bug", "tech-debt", "chore", "security")
TASK_STATUSES = ("todo", "in_progress", "review", "done", "canceled")
PRIORITIES = ("high", "medium", "low")
TASK_KEY = r"^[A-Z][A-Z0-9]{1,9}-[0-9]+$"
EPIC_KEY = r"^[A-Z][A-Z0-9]{1,9}-E[0-9]+$"
LABEL_SLUG = r"^[a-z0-9-]{1,32}$"
LABELS_MAX = 10
# The done_when the worker writes for a task made from a linked item; reads show it as no criteria.
AUTO_DONE_WHEN = "The linked work is live."
# The longest source text (`body`) an ingest item may carry.
BODY_MAX = 16000
# An ingest item's claim on another item: `<source>:<external_id>`.
CLAIM = r"^[a-z][a-z0-9_-]{1,31}:.{1,200}$"


# How many merged_into hops a merged-away task key is followed to its survivor.
MERGE_DEPTH = 5


class ValidationError(ValueError):
    pass


def parse_ts(value: str) -> int:
    """ISO 8601 with explicit offset or Z -> epoch seconds UTC (D16)."""
    try:
        s = value.strip()
        if s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
    except (ValueError, AttributeError) as e:
        raise ValidationError(f"invalid timestamp: {value!r}") from e
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValidationError("timestamp needs an explicit offset or Z")
    try:
        return int(dt.astimezone(timezone.utc).timestamp())
    except (OverflowError, OSError, ValueError) as e:
        raise ValidationError(f"timestamp out of range: {value!r}") from e


# --- ingest payload models (pydantic) ---
from typing import Annotated, Literal  # noqa: E402

from pydantic import (  # noqa: E402
    BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator)

from .decisions import ANSWERED_VIA, CONTEXT_MAX, INGEST_STATUSES, TEXT_MAX  # noqa: E402


def _http_url(v):
    if v is not None and not v.startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    return v


class AskedInIn(BaseModel):
    """Where a decision was asked (asks connector, GitHub issue #33): the kind of place, its name and its
    reference. Lenient like the rest of the decision: decisions.clean drops an unknown kind and cuts the text."""
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=40)
    name: str | None = Field(default=None, max_length=400)
    ref: str | None = Field(default=None, max_length=200)


class AskedCodeIn(BaseModel):
    """A decision code an Orca item's bot asked earlier, with the Orca chat that posted it."""
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=40)
    chat: str | None = Field(default=None, max_length=100)


ITEM_ANSWER_MAX = 2000  # his words as sent; the Worker keeps the first decisions.TEXT_MAX of them


class ItemAnswerIn(BaseModel):
    """The owner's answer to one coded question, given on the item itself (an Orca item; loopboard#58): it answers
    the open decision `code` on the board, so the board never asks him again."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(pattern=r"^D-[0-9]{1,6}$")
    text: str = Field(min_length=1, max_length=ITEM_ANSWER_MAX)
    at: StrictInt = Field(ge=0)
    by: str = Field(max_length=80, pattern=r"^human:[^\s][^\x00-\x1f]*$")
    ref: str = Field(min_length=1, max_length=80)


class UncodedAnswerIn(BaseModel):
    """What the owner answered to a question without a code, where it was asked."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=ITEM_ANSWER_MAX)
    at: StrictInt = Field(ge=0)
    by: str = Field(max_length=80, pattern=r"^human:[^\s][^\x00-\x1f]*$")
    ref: str = Field(min_length=1, max_length=80)


class UncodedAskIn(BaseModel):
    """A question an Orca item's bot asked there without its code (loopboard#108): twins.join finds the coded one."""
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=80)
    chat: str = Field(min_length=1, max_length=100)
    at: StrictInt = Field(ge=0)
    options: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(max_length=10)
    open: bool = False  # the item waits on this one now: its task shows the choices
    answer: UncodedAnswerIn | None = None


class DecisionIn(BaseModel):
    """A decision record on an ask item (docs/api.md). Strict on vocabulary (status, answered_via,
    answered_at as an int), lenient on content: decisions.clean cuts or drops the free values."""
    model_config = ConfigDict(extra="forbid")

    task: str | None = None
    options: list[str] | None = None
    pick: str | None = None
    target: str | None = None
    status: Literal[INGEST_STATUSES] = "open"  # type: ignore[valid-type]
    answer: str | None = None
    answered_by: str | None = None
    answered_via: Literal[ANSWERED_VIA] | None = None  # type: ignore[valid-type]
    answered_at: StrictInt | None = Field(default=None, ge=0)
    # The ask's own times (asks connector): when it was asked, and when a closed ask was closed.
    created_at: StrictInt | None = Field(default=None, ge=0)
    closed_at: StrictInt | None = Field(default=None, ge=0)
    outcome_evidence: str | None = None
    # Why it is asked, what the options mean, where it came from (cut to decisions.CONTEXT_MAX); a
    # context drafted from the chat afterwards says so, with its source line.
    context: str | None = None
    context_source: str | None = None
    context_drafted: StrictBool | None = None
    # Nothing waits for the answer: it stands under Later and counts nowhere. Not sent: required, so one never stays behind by accident.
    optional: StrictBool | None = None
    # Where it was asked (an Orca chat or worker, a Telegram topic, a job); a payload without it keeps the stored one.
    asked_in: AskedInIn | None = None


class CardButtonIn(BaseModel):
    """One of a question card's own choices: its id and label at the source."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=300)


class CardOptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=300)
    note: str | None = Field(default=None, max_length=500)


class CardQuestionIn(BaseModel):
    """One question of a question card. `other`: he may type an answer of his own; `text`: that is the only way."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=1000)
    note: str | None = Field(default=None, max_length=500)
    required: StrictBool = False
    mode: Literal["single", "multi", "text"]
    options: list[CardOptionIn] = Field(default_factory=list, max_length=40)
    other: StrictBool = False


class CardFormIn(BaseModel):
    """How a card may be answered on the board (loopboard#73): `confirm` (its two buttons, a reason with the second,
    options to tick with the first) or `questions`. `version` is the source's fingerprint of the card as sent: the
    delivery script answers only a card that still has it. `cut`: the text shown is not the whole text."""
    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=r"^[0-9a-f]{16,64}$")
    type: Literal["confirm", "questions"]
    reason: Literal["no", "optional", "required"] | None = None
    reason_label: str | None = Field(default=None, max_length=240)
    options: list[CardOptionIn] | None = Field(default=None, max_length=40)
    min: StrictInt | None = Field(default=None, ge=0)
    max: StrictInt | None = Field(default=None, ge=0)
    selected: list[str] | None = Field(default=None, max_length=40)
    questions: list[CardQuestionIn] | None = Field(default=None, max_length=8)
    cut: StrictBool | None = None


class CardIn(BaseModel):
    """A question card still pending on an issue at its source (loopboard#5): the agent's own words and buttons.
    `link_only`: a card that is not answered by a plain choice (it lets an agent use a tool), shown with its link."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    kind: str = Field(min_length=1, max_length=60)
    question: str = Field(min_length=1, max_length=300)
    answer_how: str | None = Field(default=None, max_length=200)
    context: str | None = Field(default=None, max_length=CONTEXT_MAX)
    url: str | None = Field(default=None, max_length=500)
    asked_at: StrictInt | None = Field(default=None, ge=0)
    buttons: list[CardButtonIn] | None = Field(default=None, max_length=40)
    link_only: StrictBool | None = None
    form: CardFormIn | None = None

    _url = field_validator("url")(_http_url)


class SettledCardIn(BaseModel):
    """A card settled at the source: what was answered, by whom and when. No `answer`: withdrawn or expired."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    answer: str | None = Field(default=None, min_length=1, max_length=TEXT_MAX)
    answered_by: str | None = Field(default=None, max_length=80, pattern=r"^(human|agent)(:.+)?$")
    answered_at: StrictInt | None = Field(default=None, ge=0)


PROGRESS_KINDS = ("comment", "report", "result", "blocked")
# Per item and request: the runner's newest 5 and, from the Orca connector's `send_own_comments`, the owner's newest
# 5 (GitHub issue #9).
PROGRESS_MAX = 10
BEAT_NOTE_MAX = 120
PROGRESS_TEXT_MAX = 300


class ProgressIn(BaseModel):
    """One plain line a runner wrote on its own record (docs/design-task-page-f.md, Part A): `ref` is the
    source's own id for it, so a re-sent line is stored once."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ref: str = Field(min_length=1, max_length=80)
    at: str
    by: str = Field(min_length=1, max_length=64)
    kind: Literal[PROGRESS_KINDS]  # type: ignore[valid-type]
    text: str = Field(min_length=1, max_length=PROGRESS_TEXT_MAX)

    @field_validator("at")
    @classmethod
    def _ts(cls, v):
        parse_ts(v)
        return v


WAIT_EVENT_MAX = 80


class WaitIn(BaseModel):
    """An item's scheduled wait (GitHub issue #7): its next wake and what can wake it sooner. Both may be null: a
    wait the source reports with nothing booked."""
    model_config = ConfigDict(extra="forbid")

    until: str | None = None
    event: str | None = Field(default=None, max_length=WAIT_EVENT_MAX)

    @field_validator("until")
    @classmethod
    def _ts(cls, v):
        if v is not None:
            parse_ts(v)
        return v

    @field_validator("event", mode="before")
    @classmethod
    def _event(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v


class ReleaseIn(BaseModel):
    """How a change stands to the release of its repo (GitHub issue #119): the repo's own project, its base branch, and for a
    merged one where it is now (docs/api.md, "Not live yet")."""
    model_config = ConfigDict(extra="forbid")

    project: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    base: str | None = Field(default=None, min_length=1, max_length=255)
    opened_at: str | None = None
    state: Literal["waiting", "live", "carried", "elsewhere"] | None = None
    role: Literal["release", "back_merge"] | None = None
    pull: int | None = Field(default=None, ge=1)

    @field_validator("opened_at")
    @classmethod
    def _ts(cls, v):
        if v is not None:
            parse_ts(v)
        return v


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str = Field(min_length=1, max_length=200)
    # Other ids this same record may have had at its source: what is stored under one goes on under `external_id`
    # (new_ids.py; GitHub issue #90).
    former_ids: list[Annotated[str, Field(min_length=1, max_length=200)]] | None = Field(default=None, max_length=50)
    title: str = Field(min_length=1, max_length=300)
    url: str | None = Field(default=None, max_length=500)
    status_category: Literal[CATEGORIES]  # type: ignore[valid-type]
    raw_status: str | None = Field(default=None, max_length=100)
    owner: str | None = Field(default=None, max_length=100)
    waiting_on: str | None = Field(default=None, pattern=r"^(agent|human|source):[A-Za-z0-9._-]{1,64}$")
    blocked_reason: Literal["needs_input", "other"] | None = None
    next_step: str | None = Field(default=None, max_length=200)
    project_key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    epic_key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9]{1,9}-E[0-9]+$")
    task_key: str | None = Field(default=None, pattern=TASK_KEY)
    last_activity_at: str
    merged_at: str | None = None
    live_at: str | None = None
    # What a pull request changes, from its file list (GitHub issue #46): a merged one that changes only docs or
    # tests has nothing to release, so it reads live once merged (NO_RELEASE). None: unknown, today's rule.
    change_scope: Literal["docs", "tests", "docs_tests", "code"] | None = None
    # Whether an open pull request can be merged now, or what it needs first (loopboard#105). None: not reported.
    merge_state: Literal["ready", "draft", "conflict", "checks_failed", "checks_running", "changes_requested", "unknown"] | None = None
    # How it stands to the release of its repo (GitHub issue #119). Sent whole each time; none sent keeps the stored one.
    release: ReleaseIn | None = None
    # An item that is itself a question for the human (asks connector): ingest gives a new open one
    # its own standalone task carrying these (docs/api.md).
    question: str | None = Field(default=None, min_length=1, max_length=300)
    answer_how: str | None = Field(default=None, max_length=200)
    reply_code: str | None = Field(default=None, max_length=40)
    decision: DecisionIn | None = None
    # An item that is itself a piece of work with a task of its own (Orca items, docs/api.md):
    # a new or unfiled one with a project gets a standalone task carrying this text.
    own_task: bool | None = None
    task_description: str | None = Field(default=None, min_length=1, max_length=2000)
    task_done_when: str | None = Field(default=None, min_length=1, max_length=300)
    # Items of any source (`<source>:<external_id>`) that belong to this item's task.
    claims: list[Annotated[str, Field(pattern=CLAIM)]] | None = Field(default=None, max_length=50)
    # Reply codes of decisions to link to this item's task.
    decision_codes: list[Annotated[str, Field(min_length=1, max_length=40)]] | None = Field(
        default=None, max_length=20)
    # Codes this item's bot asked earlier (Orca, newest first), each with the chat that posted it: linked only to
    # a decision asked in that same chat (GitHub issue #33).
    asked_codes: list[AskedCodeIn] | None = Field(default=None, max_length=20)
    # The Orca chat that is this item's own (no other item of its bot shares it; LOOPBOARD-181): a decision asked in
    # that chat, still open or asked within the last day, links to this item's task. Only the orca source sends it.
    own_chat: str | None = Field(default=None, min_length=1, max_length=100)
    # The owner's answers given on this item to its coded questions (Orca, oldest first; loopboard#58): each answers
    # its open decision on the board. Only the orca source sends them.
    decision_answers: list[ItemAnswerIn] | None = Field(default=None, max_length=20)
    # Questions asked on this item without a code (Orca; loopboard#108). Only the orca source sends them.
    uncoded_asks: list[UncodedAskIn] | None = Field(default=None, max_length=10)
    # The source's own ids for this work (a Paperclip identifier), written to the refs of the task
    # made for this item, once; title refs then file PRs that name them (docs/api.md).
    task_refs: list[Annotated[str, Field(pattern=TASK_KEY)]] | None = Field(default=None, max_length=10)
    # Filing hints (GitHub PRs, docs/design-auto-filing.md): the head branch and the issue numbers the
    # PR body closes. Stored on the item; the auto-filing pass reads them.
    branch: str | None = Field(default=None, min_length=1, max_length=200)
    closes: list[Annotated[int, Field(strict=True, ge=1)]] | None = Field(default=None, max_length=20)
    # The source's labels (GitHub issue and pull request labels): the change type rules read them
    # (docs/design-filing-format.md).
    labels: list[Annotated[str, Field(min_length=1, max_length=50)]] | None = Field(default=None, max_length=20)
    # The source's own text (a GitHub issue body, a Kanban card body), stored on the item: the task made
    # from it reads its goal, description and done when from it (docs/design-source-text.md).
    body: str | None = Field(default=None, max_length=BODY_MAX)
    # The runner's newest progress lines on this record (Orca, Kanban; docs/design-task-page-f.md, Part A).
    progress: list[ProgressIn] | None = Field(default=None, max_length=PROGRESS_MAX)
    # The agent run's newest heartbeat and its short note (Orca, Kanban, with `send_beat = true`;
    # docs/design-task-page-f.md § The heartbeat marker). A payload without a beat keeps the stored one.
    beat_at: str | None = None
    beat_note: str | None = Field(default=None, max_length=BEAT_NOTE_MAX)
    # True when the run has ended its turn and sits idle at its prompt, waiting for input (an Orca worker with
    # `activity: idle`; GitHub issue #26): it reads Not working, never Quiet. Only with `beat_at`; each payload
    # says it afresh, so one without it stores not idle.
    beat_idle: StrictBool | None = None
    # The item's scheduled wait (Orca, Kanban, with `send_wait = true`; GitHub issue #7): live state like
    # `beat_idle`, so each payload says it afresh and one without it clears a stored one.
    wait: WaitIn | None = None
    # A step an agent owes (the hermes-threads follow-ups, GitHub issue #43; docs/api.md § Follow-ups): placed by
    # the source on every ingest, whatever its filing, on the task its `task_key` or `about` names, else on the
    # task of this request's `standing` item; never left in Unfiled while a place exists.
    follow_up: StrictBool | None = None
    # Items of any source (`<source>:<external_id>`) the follow-up is about; the first one filed to an open task
    # gives the follow-up its task.
    about: list[Annotated[str, Field(pattern=CLAIM)]] | None = Field(default=None, max_length=10)
    # The question cards pending on this issue (Paperclip, with `questions = true`; loopboard#5): live state, so each
    # payload names them all, an empty list says there are none, and one without the key changes nothing. The cards
    # settled since carry what was answered there. Each becomes a decision on the issue's own task (cards.store).
    cards: list[CardIn] | None = Field(default=None, max_length=20)
    settled_cards: list[SettledCardIn] | None = Field(default=None, max_length=50)
    # The source's one standing item: its task is where a follow-up naming no known task goes. It is placed like
    # any item (its `task_key`, else its own task with `own_task`).
    standing: StrictBool | None = None

    _url = field_validator("url")(_http_url)

    @field_validator("last_activity_at", "merged_at", "live_at", "beat_at")
    @classmethod
    def _ts(cls, v):
        if v is not None:
            parse_ts(v)
        return v

    @field_validator("beat_note", mode="before")
    @classmethod
    def _note(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v

    @property
    def closed_ask_without_project(self) -> bool:
        """A closed ask may omit project_key: its decision is filed Unsorted (docs/api.md, Decisions)."""
        return (self.question is not None and not self.project_key and self.decision is not None
                and self.decision.status != "open" and self.status_category not in OPEN_CATEGORIES)

    @model_validator(mode="after")
    def _waiting(self):
        if self.status_category in OPEN_CATEGORIES and not self.waiting_on:
            raise ValidationError("waiting_on is required on open items")
        if self.question is not None and not self.project_key and not self.closed_ask_without_project:
            raise ValidationError("an item with a question needs a project_key")
        if self.decision is not None and (self.question is None or not (self.reply_code or "").strip()):
            raise ValidationError("a decision needs an item with a question and a reply_code")
        if self.beat_note is not None and self.beat_at is None:
            raise ValidationError("beat_note needs beat_at")
        if self.beat_idle and self.beat_at is None:
            raise ValidationError("beat_idle needs beat_at")
        return self


def is_note_path(ref: str) -> bool:
    """A path in the owner's notes: relative, ends in `.md`, no `..` segment (doc links and project contexts)."""
    return ref.endswith(".md") and not ref.startswith("/") and ".." not in ref.replace("\\", "/").split("/")


def _note_path(v):
    if v is not None and not is_note_path(v):
        raise ValueError("a note path is relative, ends in .md and has no .. segment")
    return v


# A project's read-only context from its wiki hub (issue #42): the hub's summary and its topic list.
CONTEXT_SUMMARY_MAX = 600
CONTEXT_LINE_MAX = 300
CONTEXT_TOPICS_MAX = 30


class TopicIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    path: str | None = Field(default=None, min_length=1, max_length=500)
    line: str | None = Field(default=None, max_length=CONTEXT_LINE_MAX)

    @field_validator("path")
    @classmethod
    def _path(cls, v):
        return _note_path(v)

    @field_validator("line", mode="before")
    @classmethod
    def _line(cls, v):
        return _ask_text(v)


class ProjectContextIn(BaseModel):
    """One project's context, as the wiki connector reads it (docs/api.md, POST /api/ingest `contexts`)."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    project_key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    hub: str | None = Field(default=None, min_length=1, max_length=500)
    summary: str | None = Field(default=None, max_length=CONTEXT_SUMMARY_MAX)
    topics: list[TopicIn] = Field(default_factory=list, max_length=CONTEXT_TOPICS_MAX)

    @field_validator("hub")
    @classmethod
    def _hub(cls, v):
        return _note_path(v)

    @field_validator("summary", mode="before")
    @classmethod
    def _summary(cls, v):
        return _ask_text(v)


# --- the list of switches (loopboard#136; docs/api.md, "Switches") ---
SWITCHES_MAX = 300
SWITCH_KEY = r"^[A-Za-z_][A-Za-z0-9_.-]{0,99}$"
_SwitchText = Annotated[str, Field(min_length=1, max_length=500)]


def day_or_moment(v):
    """A date in the list of switches: a day (`2027-01-10`), or a moment with its offset."""
    if v is not None:
        parse_ts(f"{v}T00:00:00Z" if re.fullmatch(r"\d{4}-\d\d-\d\d", v) else v)
    return v


class SwitchTestIn(BaseModel):
    """Who gets a test, and from when to when."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    share: float = Field(ge=0, le=100)
    of: str = Field(min_length=1, max_length=120)
    start: str | None = None
    result: str | None = None

    _dates = field_validator("start", "result")(day_or_moment)


class SwitchIn(BaseModel):
    """One switch: whether it is on now, and what the repo's list says about it. Never the setting's value."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    key: str = Field(pattern=SWITCH_KEY)
    on: StrictBool
    name: str = Field(min_length=1, max_length=120)
    what: _SwitchText
    kind: Literal["feature", "test", "pause"]
    since: str | None = None
    starts: str | None = None
    waits_for: _SwitchText | None = None
    next: str | None = None
    next_is: _SwitchText | None = None
    task: str | None = Field(default=None, pattern=TASK_KEY, max_length=20)
    on_hold: StrictBool = False
    test: SwitchTestIn | None = None
    cleanup: _SwitchText | None = None
    ended: str | None = None
    careful: _SwitchText | None = None
    pull: StrictInt | None = Field(default=None, ge=1)

    _dates = field_validator("since", "starts", "next", "ended")(day_or_moment)


class BrokenSwitchIn(BaseModel):
    """A switch whose entry can't be read: the board goes on with the words it had. `on` null: not known either."""
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=SWITCH_KEY)
    on: StrictBool | None = None


class SwitchReportIn(BaseModel):
    """What a run read of one repo's switches. It replaces the report before it as a whole."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    repo: str = Field(min_length=1, max_length=200)
    project: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    state: Literal["read", "none", "failed"]
    switches: list[SwitchIn] = Field(default_factory=list, max_length=SWITCHES_MAX)
    broken: list[BrokenSwitchIn] = Field(default_factory=list, max_length=SWITCHES_MAX)
    others_on: int = Field(default=0, ge=0, le=100_000)
    problem: str | None = Field(default=None, min_length=1, max_length=300)


class SwitchesIn(BaseModel):
    """The reports of some repos, and the name of every repo that has a list: the board drops the list of any other."""
    model_config = ConfigDict(extra="forbid")

    repos: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=500)
    reports: list[SwitchReportIn] = Field(max_length=50)


def whole(v):
    """The same JSON value with every broken character replaced (GitHub issue #93). JSON can carry half of a surrogate pair,
    which a tool leaves when it cuts text by length; no UTF-8 text can hold it, so storing it failed the whole request."""
    if isinstance(v, str):
        try:
            v.encode()
        except UnicodeEncodeError:
            return v.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        return v
    if isinstance(v, dict):
        return {whole(k): whole(x) for k, x in v.items()}
    return [whole(x) for x in v] if isinstance(v, list) else v


class IngestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    _whole = model_validator(mode="before")(whole)

    source: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,31}$")
    items: list[ItemIn] = Field(max_length=100)
    # Project contexts (issue #42), stored after the items; absent or empty, the request is the one before them.
    contexts: list[ProjectContextIn] = Field(default_factory=list, max_length=100)
    # The source's full set of still-open external ids (a full listing, GitHub issue #43): every open item of this
    # source outside it and outside this request's items is closed. Absent, nothing is closed (a partial run).
    still_open: list[Annotated[str, Field(min_length=1, max_length=200)]] | None = Field(default=None,
                                                                                       max_length=5000)
    # The repos' lists of switches (loopboard#136), stored after the items; absent, nothing about them changes.
    switches: SwitchesIn | None = None


# --- write API models ---
_WAITING = r"^(agent|human|source):[A-Za-z0-9._-]{1,64}$"


def _description(v):
    """Epic goal (shown as "Description"): stripped, never blank. None passes through for PATCH, where
    writes.NOT_NULL rejects an explicit null; EpicIn's `str` type already refuses None."""
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("goal cannot be blank")
    return v


ASK_KINDS = ("decide", "review", "release", "confirm")


def _ask_text(v):
    """Ask fields (question, answer_how, reply_code): stripped; blank counts as missing (None).
    Runs before the length check, so the limits apply to the stripped text."""
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


_ASK_TEXT = ("question", "answer_how", "reply_code")


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    name: str = Field(min_length=1, max_length=100)


class EpicIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(max_length=2000)
    stage: Literal[STAGES] = "idea"  # type: ignore[valid-type]
    owner: str | None = Field(default=None, max_length=100)
    next_step: str | None = Field(default=None, max_length=200)
    waiting_on: str | None = Field(default=None, pattern=_WAITING)
    home_url: str | None = Field(default=None, max_length=500)
    spec_url: str | None = Field(default=None, max_length=500)
    plan_url: str | None = Field(default=None, max_length=500)
    # Backlog means parked, so it is only ever asked for (issue #69).
    manual_column: Literal[EPIC_MANUAL_COLUMNS] = "todo"  # type: ignore[valid-type]
    question: str | None = Field(default=None, max_length=300)
    answer_how: str | None = Field(default=None, max_length=200)
    reply_code: str | None = Field(default=None, max_length=80)
    change_type: Literal[CHANGE_TYPES] | None = None  # type: ignore[valid-type]
    collection: bool = False  # a collection of small fixes: it and its tasks need no design or plan (loopboard#107)

    _urls = field_validator("home_url", "spec_url", "plan_url")(_http_url)
    _goal = field_validator("goal")(_description)
    _ask = field_validator(*_ASK_TEXT, mode="before")(_ask_text)

    @model_validator(mode="after")
    def _waiting(self):
        if self.manual_column != "canceled" and not self.waiting_on:
            raise ValidationError("waiting_on is required unless the epic is canceled")
        return self


class EpicPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    goal: str | None = Field(default=None, max_length=2000)
    stage: Literal[STAGES] | None = None  # type: ignore[valid-type]
    owner: str | None = Field(default=None, max_length=100)
    next_step: str | None = Field(default=None, max_length=200)
    waiting_on: str | None = Field(default=None, pattern=_WAITING)
    home_url: str | None = Field(default=None, max_length=500)
    spec_url: str | None = Field(default=None, max_length=500)
    plan_url: str | None = Field(default=None, max_length=500)
    manual_column: Literal[EPIC_MANUAL_COLUMNS] | None = None  # type: ignore[valid-type]
    question: str | None = Field(default=None, max_length=300)
    answer_how: str | None = Field(default=None, max_length=200)
    reply_code: str | None = Field(default=None, max_length=80)
    # A person's choice: stored as `manual` and never overwritten; null hands it back to the rules and the AI.
    change_type: Literal[CHANGE_TYPES] | None = None  # type: ignore[valid-type]
    collection: bool | None = None  # true: a collection of small fixes; false or null: an ordinary epic

    _urls = field_validator("home_url", "spec_url", "plan_url")(_http_url)
    _goal = field_validator("goal")(_description)
    _ask = field_validator(*_ASK_TEXT, mode="before")(_ask_text)


class FilingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filing: Literal["epic", "standalone", "ignored"]
    epic_key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9]{1,9}-E[0-9]+$")
    project_key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9]{1,9}$")


_Refs = list[str]


def _refs(v):
    if v is None:
        return v
    out = []
    for r in v:
        r = r.strip() if isinstance(r, str) else r
        if not isinstance(r, str) or not re.fullmatch(TASK_KEY, r):
            raise ValueError("refs look like ABC-123")
        if r not in out:
            out.append(r)
    return out


def _labels(v):
    """A lowercase slug each, duplicates merged in order; null is refused."""
    if v is None:
        raise ValueError("labels cannot be null")
    out = []
    for name in v:
        if not isinstance(name, str) or not re.fullmatch(LABEL_SLUG, name):
            raise ValueError("a label is a lowercase slug of 1-32 characters: a-z, 0-9, -")
        if name not in out:
            out.append(name)
    return out


class TaskIn(BaseModel):
    """A new task. Strings are stripped first, so a blank field fails its min_length (422)."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=2000)
    done_when: str = Field(min_length=1, max_length=300)
    goal: str | None = Field(default=None, min_length=1, max_length=100)
    labels: list[str] | None = Field(default=None, max_length=LABELS_MAX)
    owner: str = Field(min_length=1, max_length=100)
    waiting_on: str = Field(pattern=_WAITING)
    type: Literal[TASK_TYPES] = "task"  # type: ignore[valid-type]
    priority: Literal[PRIORITIES] = "medium"  # type: ignore[valid-type]
    epic_key: str | None = Field(default=None, pattern=EPIC_KEY)
    no_epic: bool = False  # it fits no epic
    refs: _Refs = Field(default_factory=list, max_length=10)
    item_id: int | None = None
    question: str | None = Field(default=None, max_length=300)
    answer_how: str | None = Field(default=None, max_length=200)
    reply_code: str | None = Field(default=None, max_length=80)
    ask_kind: Literal[ASK_KINDS] | None = None  # type: ignore[valid-type]
    not_before: int | None = Field(default=None, ge=0)
    work_kind: Literal[WORK_KINDS] | None = None  # type: ignore[valid-type]
    change_type: Literal[CHANGE_TYPES] | None = None  # type: ignore[valid-type]

    _refs = field_validator("refs")(_refs)
    _labels = field_validator("labels")(_labels)
    _ask = field_validator(*_ASK_TEXT, mode="before")(_ask_text)

    @model_validator(mode="after")
    def _kind(self):
        if self.question and not self.ask_kind:
            self.ask_kind = "decide"
        if self.no_epic and self.epic_key:
            raise ValueError("a task with an epic cannot be marked as fitting none")
        return self


class TaskPatch(BaseModel):
    """Every field optional; `epic_key: null` moves the task to No epic. Explicit nulls on the
    required text fields are refused in writes.patch_task."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    done_when: str | None = Field(default=None, min_length=1, max_length=300)
    goal: str | None = Field(default=None, min_length=1, max_length=100)
    labels: list[str] | None = Field(default=None, max_length=LABELS_MAX)
    owner: str | None = Field(default=None, min_length=1, max_length=100)
    waiting_on: str | None = Field(default=None, pattern=_WAITING)
    type: Literal[TASK_TYPES] | None = None  # type: ignore[valid-type]
    priority: Literal[PRIORITIES] | None = None  # type: ignore[valid-type]
    epic_key: str | None = Field(default=None, pattern=EPIC_KEY)
    no_epic: bool | None = None  # true: it fits no epic; false: it needs one; null: nobody has said
    refs: _Refs | None = Field(default=None, max_length=10)
    question: str | None = Field(default=None, max_length=300)
    answer_how: str | None = Field(default=None, max_length=200)
    reply_code: str | None = Field(default=None, max_length=80)
    ask_kind: Literal[ASK_KINDS] | None = None  # type: ignore[valid-type]
    not_before: int | None = Field(default=None, ge=0)
    work_kind: Literal[WORK_KINDS] | None = None  # type: ignore[valid-type]
    change_type: Literal[CHANGE_TYPES] | None = None  # type: ignore[valid-type]

    _refs = field_validator("refs")(_refs)
    _labels = field_validator("labels")(_labels)
    _ask = field_validator(*_ASK_TEXT, mode="before")(_ask_text)


DOC_ROLES = ("design", "plan", "artifact", "adr", "research", "other")
DOC_KINDS = ("note", "url")
DOC_LINKS_MAX = 20
SUBJECT_KEY = r"^[A-Z][A-Z0-9]{1,9}-E?[0-9]+$"


class DocLinkIn(BaseModel):
    """One doc link (docs/api.md, Doc links): a note path in the owner's notes or an http(s) URL."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal[DOC_KINDS]  # type: ignore[valid-type]
    ref: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=200)
    role: Literal[DOC_ROLES]  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _ref(self):
        if self.kind == "url":
            _http_url(self.ref)
        elif not is_note_path(self.ref):
            raise ValueError("a note ref is a relative path ending in .md, with no .. segment")
        return self


class DocLinksPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(pattern=SUBJECT_KEY)
    links: list[DocLinkIn] = Field(max_length=DOC_LINKS_MAX)


class TaskStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[TASK_STATUSES]  # type: ignore[valid-type]


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_key: str = Field(pattern=TASK_KEY)


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    into: str = Field(pattern=TASK_KEY)


class DeployedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    live_at: str

    @field_validator("live_at")
    @classmethod
    def _ts(cls, v):
        parse_ts(v)
        return v


class RelationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_type: Literal["epic", "item", "task"]
    from_id: int
    to_type: Literal["epic", "item", "task"]
    to_id: int


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stall_hours: float = Field(gt=0, le=8760)


# --- the filing reader (docs/design-filing-reader.md) ---

class NoteIn(BaseModel):
    """A design note the first model could choose for a record."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ref: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=200)
    about: str = Field(default="", max_length=400)
    role: Literal["design", "plan"] = "design"

    @field_validator("ref")
    @classmethod
    def _path(cls, v):
        if not is_note_path(v):
            raise ValueError("a note ref is a relative path ending in .md, with no .. segment")
        return v


class ReadIn(BaseModel):
    """What the first model said about one record. A name of something that does not exist counts as no answer."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ref: str = Field(pattern=r"^(item|task|decision):[0-9]{1,12}$")
    hash: str = Field(max_length=64)
    project: str | None = Field(default=None, max_length=40)
    epic: str | None = Field(default=None, max_length=40)
    epic2: str | None = Field(default=None, max_length=40)
    task: str | None = Field(default=None, max_length=40)
    task2: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=500)
    project_sure: int = Field(default=0, ge=0, le=100)
    epic_sure: int = Field(default=0, ge=0, le=100)
    task_sure: int = Field(default=0, ge=0, le=100)
    note_sure: int = Field(default=0, ge=0, le=100)
    notes: list[NoteIn] = Field(default=[], max_length=10)
    why: str = Field(default="", max_length=1000)
    goal: str | None = Field(default=None, max_length=2000)
    done_when: str | None = Field(default=None, max_length=2000)


class ReadingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[ReadIn] = Field(min_length=1, max_length=5)


class ProposalIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    project: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    new_name: str | None = Field(default=None, min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(min_length=1, max_length=1000)
    why: str = Field(default="", max_length=1000)
    members: list[str] = Field(min_length=3, max_length=50)


class ProposalsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    groups: list[ProposalIn] = Field(max_length=10)
