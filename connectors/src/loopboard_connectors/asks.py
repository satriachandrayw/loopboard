"""Asks file connector (read-only): one JSON file of decisions an agent is waiting on the human for,
written by the owner's assistant. Each ask becomes an Item carrying its own question and reply code;
the Worker gives a new open one its own task on Needs you. Answering stays in chat.

File shape: {"asks": [{"code", "question", "project", "status", "updated_at", "url"?}]}, plus optional
decision keys (see DECISION_KEYS). An ask with a bad core field, an unknown decision_status or an unknown
answered_via is skipped and reported (runs.Skips), and the others are sent; a file that cannot be read, or in
which no ask can, fails the run. Any other bad optional decision value is cut or dropped and counted.
"""
from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import routing
from .contract import ConfigError, Item, SourceError
from .runs import Skips

STATUSES = ("open", "answered", "resolved", "expired", "dropped")
DECISION_STATUSES = ("open", "answered", "done", "failed", "moot", "expired", "dropped")
DECISION_VIAS = ("loopboard", "telegram")
DECISION_KEYS = ("decision_status", "task", "options", "pick", "target", "answer", "answered_by",
                 "answered_via", "answered_at", "outcome_evidence", "context", "context_source",
                 "context_drafted", "asked_in", "optional")
TASK_KEY = re.compile(r"^[A-Z][A-Z0-9]{1,9}-E?\d{1,6}$")
PROJECT_KEY = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
TARGET = re.compile(r"^(thread|kanban:[^\s]{1,100}|paperclip:[^\s]{1,100}|github:[\w.-]+/[\w.-]+#\d{1,9})$")
PICK_LETTER = re.compile(r"^[a-z]{1,2}$")
ANSWERED_BY = re.compile(r"^(human|agent)(:.+)?$")
OPTION_MAX = 80
OPTIONS_MAX = 6
BY_MAX = 100
ANSWER_HOW = "Reply to your agent in chat with the code and your answer."
TEXT_MAX = 300
CONTEXT_MAX = 1000
CONTEXT_SOURCE_MAX = 200
# Where it was asked (`asked_in`): the kinds of place the Worker stores, and how long its name and reference may be.
ASKED_KINDS = ("orca_chat", "orca_worker", "telegram", "job")
ASKED_NAME_MAX = 120
ASKED_REF_MAX = 100
CODE_MAX = 40
URL_MAX = 500
_STRIP = re.compile(r"[\s_-]+")


def normalise(name: str) -> str:
    """Project name match key: lowercase, without spaces, '-' and '_' ("Cek Mitra" = "cekmitra")."""
    return _STRIP.sub("", name).lower()


@dataclass(frozen=True)
class Place:
    """A chat topic or job whose questions carry no project the board knows (`[[asks.places]]`): where they go instead of the
    default. A product a question names wins; else `project`, for what is about the agents themselves."""
    names: frozenset  # normalised
    project: str
    products: tuple[tuple[str, str], ...]  # (normalised name, project key)

    def key(self, *texts) -> str:
        """The project of the one product named, looked for in the question first and in its context only when that names none."""
        for text in texts:
            flat = normalise(text) if isinstance(text, str) else ""
            hit = {to for word, to in self.products if word in flat}
            if hit:
                return hit.pop() if len(hit) == 1 else self.project
        return self.project


def parse_places(raw) -> tuple[Place, ...]:
    where, out, seen = "[[asks.places]]", [], set()
    if not isinstance(raw, list):
        raise ConfigError(f"{where} must be a list of tables")
    for p in raw:
        if not isinstance(p, dict) or set(p) - {"names", "project", "products"}:
            raise ConfigError(f"{where} takes only names, project and products")
        names, products = p.get("names"), p.get("products", {})
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and normalise(n) for n in names):
            raise ConfigError(f"{where} names must list the names of chats or jobs")
        if not isinstance(p.get("project"), str) or not PROJECT_KEY.match(p["project"]):
            raise ConfigError(f"{where} project must be a project key")
        if not isinstance(products, dict) or not all(normalise(w) and isinstance(k, str) and PROJECT_KEY.match(k) for w, k in products.items()):
            raise ConfigError(f"{where} products must map product names to project keys")
        mine = frozenset(map(normalise, names))
        if mine & seen:
            raise ConfigError(f"{where} names one place twice")
        seen |= mine
        out.append(Place(mine, p["project"], tuple((normalise(w), k) for w, k in products.items())))
    return tuple(out)


def place_of(ask: dict, places) -> Place | None:
    at = ask.get("asked_in")
    name = at.get("name") if isinstance(at, dict) else None
    return next((p for p in places if normalise(name) in p.names), None) if isinstance(name, str) else None


def _iso(epoch) -> str:
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _field(ask: dict, key: str):
    if key not in ask:
        raise SourceError(f"ask is missing field: {key}")
    return ask[key]


def _text(ask: dict, key: str) -> str:
    v = _field(ask, key)
    if not isinstance(v, str) or not v.strip():
        raise SourceError(f"ask field {key} must be a non-empty string")
    return v.strip()


def _decision(ask: dict, stats: dict | None = None) -> dict | None:
    """Build the decision object from the flat decision keys. Lenient on content (a bad or long value is
    cut or dropped and counted in stats["decision_fields_dropped"]), strict on vocabulary (an unknown
    decision_status or answered_via skips the ask). None when the ask has no decision key."""
    present = [k for k in DECISION_KEYS if ask.get(k) is not None and not (k == "optional" and ask[k] is False)]
    if not present:
        return None
    code = ask.get("code")
    if "decision_status" not in present:
        raise SourceError(f"ask {code}: decision keys need decision_status")

    def drop():
        if stats is not None:
            stats["decision_fields_dropped"] = stats.get("decision_fields_dropped", 0) + 1

    status = ask["decision_status"]
    if status not in DECISION_STATUSES:
        raise SourceError(f"ask {code}: unknown decision_status")
    d: dict = {"status": status}

    def text(key: str, limit: int):
        v = ask.get(key)
        if v is None:
            return None
        if not isinstance(v, str) or not v.strip():
            drop()
            return None
        v = v.strip()
        if len(v) > limit:
            drop()
            v = v[:limit]
        return v

    task = ask.get("task")
    if task is not None:
        if isinstance(task, str) and TASK_KEY.match(task.strip()):
            d["task"] = task.strip()
        else:
            drop()
    options: list[str] = []
    raw = ask.get("options")
    if raw is not None:
        if not isinstance(raw, list):
            drop()
        else:
            for o in raw:
                o = o.strip() if isinstance(o, str) else ""
                if not o:
                    drop()
                    continue
                if len(o) > OPTION_MAX:
                    drop()
                    o = o[:OPTION_MAX]
                options.append(o)
            if len(options) > OPTIONS_MAX:
                drop()
                options = options[:OPTIONS_MAX]
        if options:
            d["options"] = options
    pick = ask.get("pick")
    if pick is not None:
        if isinstance(pick, str) and (pick.strip() in options or PICK_LETTER.match(pick.strip())):
            d["pick"] = pick.strip()
        else:
            drop()
    target = ask.get("target")
    if target is not None:
        if isinstance(target, str) and TARGET.match(target.strip()):
            d["target"] = target.strip()
        else:
            drop()
    for key in ("answer", "outcome_evidence"):
        v = text(key, TEXT_MAX)
        if v is not None:
            d[key] = v
    by = ask.get("answered_by")
    if by is not None:
        if isinstance(by, str) and len(by.strip()) <= BY_MAX and ANSWERED_BY.match(by.strip()):
            d["answered_by"] = by.strip()
        else:
            drop()
    via = ask.get("answered_via")
    if via is not None:
        if via not in DECISION_VIAS:
            raise SourceError(f"ask {code}: unknown answered_via")
        d["answered_via"] = via
    at = ask.get("answered_at")
    if at is not None:
        if isinstance(at, bool) or not isinstance(at, int) or at < 0:
            drop()
        else:
            d["answered_at"] = at
    # Context (light Markdown, line breaks kept), its one-line source and the drafted mark travel together.
    context = text("context", CONTEXT_MAX)
    source = text("context_source", CONTEXT_SOURCE_MAX)
    drafted = ask.get("context_drafted")
    if drafted is not None and not isinstance(drafted, bool):
        drop()
        drafted = None
    if context is not None:
        d["context"] = context
        if source is not None:
            d["context_source"] = " ".join(source.split())
        if drafted is not None:
            d["context_drafted"] = drafted
    # Sent only when true, so other payloads stay as they were (an older Worker refuses the key). Anything else is a required question.
    optional = ask.get("optional")
    if optional is True:
        d["optional"] = True
    elif optional is not None and optional is not False:
        drop()
    asked = _asked_in(ask.get("asked_in"), drop)
    if asked is not None:
        d["asked_in"] = asked
    for k in ("created_at", "closed_at"):  # the ask's own times; not decision keys (no decision for an open ask)
        v = ask.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            d[k] = v
    return d


def _asked_in(raw, drop) -> dict | None:
    """`{kind, name?, ref?}`: an object with a known kind, its name one line cut to ASKED_NAME_MAX and its
    reference cut to ASKED_REF_MAX (each cut, a value that is not a string or an unknown kind is one drop)."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or raw.get("kind") not in ASKED_KINDS:
        drop()
        return None
    out = {"kind": raw["kind"]}
    for key, limit in (("name", ASKED_NAME_MAX), ("ref", ASKED_REF_MAX)):
        v = raw.get(key)
        if v is None:
            continue
        if not isinstance(v, str) or not v.strip():
            drop()
            continue
        v = " ".join(v.split())
        if len(v) > limit:
            drop()
            v = v[:limit]
        out[key] = v
    return out


def map_ask(ask, *, source: str, human: str, projects: dict[str, str], default_project: str,
            stats: dict | None = None, route: routing.Route = routing.identity, places: tuple[Place, ...] = ()) -> Item:
    if not isinstance(ask, dict):
        raise SourceError("ask must be an object")
    code = _text(ask, "code")
    if len(code) > CODE_MAX:
        raise SourceError(f"ask code longer than {CODE_MAX} characters")
    question = _text(ask, "question")[:TEXT_MAX]
    project = _field(ask, "project")
    if project is not None and not isinstance(project, str):
        raise SourceError(f"ask {code}: project must be a string")
    status = _field(ask, "status")
    if status not in STATUSES:
        raise SourceError(f"ask {code}: unknown status")
    updated = _field(ask, "updated_at")
    if isinstance(updated, bool) or not isinstance(updated, (int, float)) or not math.isfinite(updated) \
            or updated < 0:
        raise SourceError(f"ask {code}: updated_at must be epoch seconds")
    url = ask.get("url")
    if url is not None and (not isinstance(url, str) or len(url) > URL_MAX
                            or not url.startswith(("http://", "https://"))):
        raise SourceError(f"ask {code}: url must be http(s)")
    names = {normalise(k): v for k, v in projects.items()}
    decision = _decision(ask, stats)
    is_open = status == "open"
    # A closed ask (ask and decision both closed) whose project is unmapped goes with no project: the Worker
    # files its decision Unsorted. An open ask keeps the default project, because its Needs you task needs one.
    closed = not is_open and decision is not None and decision["status"] != "open"
    key = names.get(normalise(project or ""))
    if key is None and (place := place_of(ask, places)) is not None:
        key = place.key(question, ask.get("context"))
    key = key or (None if closed else default_project)
    # Routing rules read the question, its context and its task key (one project name, two products).
    key = route(key, texts=[question, ask.get("context") if isinstance(ask.get("context"), str) else None],
                keys=[ask.get("task") if isinstance(ask.get("task"), str) else None])
    return Item(
        source=source, external_id=code, title=question, url=url,
        status_category="todo" if is_open else "done", raw_status=status, owner=None,
        waiting_on=f"human:{human}" if is_open else None, blocked_reason=None, next_step=None,
        project_key=key, epic_key=None, last_activity_at=_iso(updated),
        question=question, answer_how=ANSWER_HOW, reply_code=code,
        decision=decision,
    )


def load(path) -> list:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError:
        raise SourceError("cannot read asks file") from None
    except ValueError:
        raise SourceError("unparseable asks file") from None
    if not isinstance(data, dict) or not isinstance(data.get("asks"), list):
        raise SourceError('asks file must be {"asks": [...]}')
    return data["asks"]


def collect(path, *, source: str, human: str, projects: dict[str, str], default_project: str,
            stats: dict | None = None, route: routing.Route = routing.identity,
            skips: Skips | None = None, places: tuple[Place, ...] = ()) -> list[Item]:
    stats = {} if stats is None else stats
    skips = Skips() if skips is None else skips
    items = []
    for n, a in enumerate(load(path), 1):
        try:
            items.append(map_ask(a, source=source, human=human, projects=projects, default_project=default_project,
                                 stats=stats, route=route, places=places))
        except (SourceError, KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError) as e:
            code = a.get("code") if isinstance(a, dict) else None
            skips.add(code if isinstance(code, str) and code.strip() else f"ask {n} in the file", e)
    skips.require(len(items))
    if stats.get("decision_fields_dropped"):
        print(f"decision_fields_dropped: {stats['decision_fields_dropped']}", file=sys.stderr)
    return items
