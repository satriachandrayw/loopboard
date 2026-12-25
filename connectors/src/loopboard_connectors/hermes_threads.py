"""Hermes chat-thread connector: one item per open owed follow-up, read from a signals file.

The host writes the signals file (`{"signals": [...], "errors": [...], "written_at": N}`); this module only reads
it. Only FIELDS leave the host: every other key, message text included, is dropped at load. A signal becomes a row
after it appears in `threshold` consecutive runs; a run where it is absent resets its count.

Each row is an agent follow-up (GitHub issue #43): a step the agent owes, not filing work for the owner. The Worker
puts it on the task it is `about` (a card review names its Kanban card; the feed may name others), else on the task
of the source's one standing row, which every request carries. It is the agent's step (todo, waiting on the agent)
unless the signal says `needs_input`. A feed that is fresh and reports no source error is a full listing: the run
sends every signal id still open (`still_open`, sent rows and rows below the threshold alike), and the Worker closes
the source's other open rows. A partial feed (a source error, a stale file, no `errors` list) closes nothing, and
neither does a run that skipped a signal it could not read; both are reported (runs.Skips).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .contract import Item, SourceError
from .runs import Skips

SOURCE = "hermes-threads"
KINDS = ("promise_forgotten", "promise_unclear", "reply_unanswered", "midturn_stopped", "card_idle",
         "cron_failed", "background_lost")
FIELDS = ("id", "kind", "title", "next_step", "link", "seen_at", "about", "needs_input")
MAX_TITLE = 120
MAX_NEXT_STEP = 200
SECRET_RE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|lb_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9]{16,})")
AGENT = "agent:hermes"
STANDING_ID = "standing"
STANDING_TITLE = "Hermes owed follow-ups"
STANDING_TEXT = ("Steps Hermes owes that name no task of their own (a lost background check, a failing scheduled "
                 "job, an owed reply). Each row closes by itself once its cause is gone.")
STANDING_DONE = "Never done: a standing task. It is clear when no row is open on it."
# A full listing must be this fresh: the sync writes the feed just before the connector runs.
MAX_FEED_AGE = 3600
REF = re.compile(r"^[a-z][a-z0-9_-]{1,31}:.{1,200}$")
MAX_ABOUT = 10


def scrub(text: str) -> str:
    return SECRET_RE.sub("***", text)


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _about(s: dict) -> list[str] | None:
    """What a row is about: a card review names its Kanban card (`card_idle:<card id>`), plus any
    `<source>:<external_id>` refs the feed sends in `about`."""
    refs = []
    if s["kind"] == "card_idle" and ":" in s["id"]:
        refs.append("kanban:" + s["id"].split(":", 1)[1])
    raw = s.get("about")
    for r in raw if isinstance(raw, list) else ():
        if isinstance(r, str) and REF.match(r) and r not in refs:
            refs.append(r)
    return refs[:MAX_ABOUT] or None


def _clean(raw) -> dict:
    """The signal's own fields. SourceError for one that cannot be read."""
    if not isinstance(raw, dict):
        raise SourceError("not an object")
    s = {k: raw[k] for k in FIELDS if k in raw}
    if not isinstance(s.get("id"), str) or not s["id"].strip():
        raise SourceError("it has no id")
    if s.get("kind") not in KINDS:
        raise SourceError("unknown kind")
    title = s.get("title")
    s["title"] = scrub(_clip(title if isinstance(title, str) and title.strip() else s["id"], MAX_TITLE))
    step = s.get("next_step")
    s["next_step"] = scrub(_clip(step, MAX_NEXT_STEP)) if isinstance(step, str) and step.strip() else None
    link = s.get("link")
    s["link"] = link if isinstance(link, str) and link.strip() else None
    s["about"] = _about(s)
    s["needs_input"] = s.get("needs_input") is True
    return s


def _read(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        raise SourceError(f"signals file cannot be read: {e.strerror or 'error'}") from None
    except ValueError:
        raise SourceError("signals file is not valid JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("signals"), list):
        raise SourceError("signals file must hold a signals list")
    return data


def _signals(data: dict, skips: Skips) -> list[dict]:
    out = []
    for n, raw in enumerate(data["signals"], 1):
        try:
            out.append(_clean(raw))
        except SourceError as e:
            rid = raw.get("id") if isinstance(raw, dict) else None
            skips.add(rid if isinstance(rid, str) and rid.strip() else f"signal {n} in the file", e)
    skips.require(len(out))
    errors = data.get("errors")
    for e in errors if isinstance(errors, list) else ():  # `<part>: <message>`: a part the feed could not read
        part, _, why = str(e).partition(":")
        skips.add(f"feed: {part.strip()}", scrub(why.strip()) or "could not be read")
    return out


def load_signals(path) -> list[dict]:
    return _signals(_read(path), Skips())


def _complete(data: dict, now: int) -> bool:
    """A full listing: the feed lists its source errors and has none, and it was written within MAX_FEED_AGE."""
    errors, written = data.get("errors"), data.get("written_at")
    if not isinstance(errors, list) or errors:
        return False
    if not isinstance(written, (int, float)) or isinstance(written, bool):
        return False
    return now - written <= MAX_FEED_AGE


def owner_for(kind: str, human: str, needs_input: bool = False) -> str:
    """Every follow-up is the agent's step; only a signal that says it needs his input waits on him."""
    return "human:" + human if needs_input else AGENT


def _iso(value) -> str:
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            dt = datetime.fromtimestamp(value, timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        dt = datetime.fromtimestamp(0, timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_for(signal: dict, *, human: str, project_key: str) -> Item:
    needs = bool(signal.get("needs_input"))
    owner = owner_for(signal["kind"], human, needs)
    return Item(
        source=SOURCE, external_id=signal["id"], title=signal["title"], url=signal.get("link"),
        status_category="blocked" if needs else "todo",
        raw_status=signal["kind"], owner=owner, waiting_on=owner,
        blocked_reason="needs_input" if needs else None,
        next_step=signal.get("next_step"), project_key=project_key, epic_key=None,
        last_activity_at=_iso(signal.get("seen_at")), follow_up=True, about=signal.get("about"))


def standing_row(*, project_key: str, now: int, task_key: str | None = None, title: str | None = None) -> Item:
    """The source's standing row: its task holds the follow-ups that name no task. With `task_key` it joins that
    task; without, the Worker makes it a task of its own in the project, once."""
    return Item(
        source=SOURCE, external_id=STANDING_ID, title=title or STANDING_TITLE, url=None,
        status_category="in_progress", raw_status="standing", owner=AGENT, waiting_on=AGENT, blocked_reason=None,
        next_step=None, project_key=project_key, epic_key=None, last_activity_at=_iso(now), task_key=task_key,
        own_task=True, task_description=STANDING_TEXT, task_done_when=STANDING_DONE, standing=True)


def step(state: dict, signals: list[dict], *, threshold: int) -> tuple[list[dict], dict]:
    new: dict = {}
    ready = []
    for s in signals:
        if s["id"] in new:
            continue
        new[s["id"]] = int(state.get(s["id"], 0)) + 1
        if new[s["id"]] >= threshold:
            ready.append(s)
    return ready, new


def _read_state(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items()
            if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v > 0}


def _write_state(path, state: dict) -> None:
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)
    except OSError as e:
        raise SourceError(f"state file cannot be written: {e.strerror or 'error'}") from None


@dataclass
class Run:
    items: list[Item]
    standing: Item
    still_open: list[str] | None  # None: not a full listing, so nothing is closed


def collect_run(signals_path, state_path, *, human: str, project_key: str, threshold: int, now: int,
                write_state: bool = True, standing_task: str | None = None,
                standing_title: str | None = None, skips: Skips | None = None) -> Run:
    data = _read(signals_path)
    skips = Skips() if skips is None else skips
    signals = _signals(data, skips)
    for s in signals:
        if "seen_at" not in s:
            s["seen_at"] = now
    ready, new_state = step(_read_state(state_path), signals, threshold=threshold)
    if write_state:
        _write_state(state_path, new_state)
    ready.sort(key=lambda s: s["id"])
    still = sorted({s["id"] for s in signals} | {STANDING_ID}) if _complete(data, now) and not skips else None
    return Run([row_for(s, human=human, project_key=project_key) for s in ready],
               standing_row(project_key=project_key, now=now, task_key=standing_task, title=standing_title), still)


def collect(signals_path, state_path, *, human: str, project_key: str, threshold: int, now: int,
            write_state: bool = True) -> list[Item]:
    """The follow-up rows of one run (the rows `collect_run` sends besides the standing row)."""
    return collect_run(signals_path, state_path, human=human, project_key=project_key, threshold=threshold,
                       now=now, write_state=write_state).items
