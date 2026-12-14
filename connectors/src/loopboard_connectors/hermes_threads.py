"""Hermes chat-thread connector: one item per open owed follow-up, read from a signals file.

The host writes the signals file (`{"signals": [...]}`); this module only reads it. Only FIELDS leave
the host: every other key, message text included, is dropped at load. A signal becomes a row after it
appears in `threshold` consecutive runs; a run where it is absent resets its count. Each run sends the
full open set, so a row whose signal is gone is not sent and Loopboard closes it.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .contract import Item, SourceError

SOURCE = "hermes-threads"
KINDS = ("promise_forgotten", "promise_unclear", "reply_unanswered", "midturn_stopped", "card_idle",
         "cron_failed", "background_lost")
FIELDS = ("id", "kind", "title", "next_step", "link", "seen_at")
MAX_TITLE = 120
MAX_NEXT_STEP = 200
SECRET_RE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|lb_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9]{16,})")
AGENT_KINDS = ("midturn_stopped", "cron_failed")


def scrub(text: str) -> str:
    return SECRET_RE.sub("***", text)


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def load_signals(path) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        raise SourceError(f"signals file cannot be read: {e.strerror or 'error'}") from None
    except ValueError:
        raise SourceError("signals file is not valid JSON") from None
    signals = data.get("signals") if isinstance(data, dict) else None
    if not isinstance(signals, list):
        raise SourceError("signals file must hold a signals list")
    out = []
    for raw in signals:
        if not isinstance(raw, dict):
            continue
        s = {k: raw[k] for k in FIELDS if k in raw}
        if s.get("kind") not in KINDS:
            continue
        if not isinstance(s.get("id"), str) or not s["id"].strip():
            continue
        title = s.get("title")
        s["title"] = scrub(_clip(title if isinstance(title, str) and title.strip() else s["id"], MAX_TITLE))
        step = s.get("next_step")
        s["next_step"] = scrub(_clip(step, MAX_NEXT_STEP)) if isinstance(step, str) and step.strip() else None
        link = s.get("link")
        s["link"] = link if isinstance(link, str) and link.strip() else None
        out.append(s)
    return out


def owner_for(kind: str, human: str) -> str:
    return "agent:hermes" if kind in AGENT_KINDS else "human:" + human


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
    owner = owner_for(signal["kind"], human)
    on_human = owner.startswith("human:")
    return Item(
        source=SOURCE, external_id=signal["id"], title=signal["title"], url=signal.get("link"),
        status_category="blocked" if on_human else "in_progress",
        raw_status=signal["kind"], owner=owner, waiting_on=owner,
        blocked_reason="needs_input" if on_human else None,
        next_step=signal.get("next_step"), project_key=project_key, epic_key=None,
        last_activity_at=_iso(signal.get("seen_at")))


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


def collect(signals_path, state_path, *, human: str, project_key: str, threshold: int, now: int,
            write_state: bool = True) -> list[Item]:
    signals = load_signals(signals_path)
    for s in signals:
        if "seen_at" not in s:
            s["seen_at"] = now
    ready, new_state = step(_read_state(state_path), signals, threshold=threshold)
    if write_state:
        _write_state(state_path, new_state)
    ready.sort(key=lambda s: s["id"])
    return [row_for(s, human=human, project_key=project_key) for s in ready]
