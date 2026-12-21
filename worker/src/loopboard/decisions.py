"""Decision records: constants, cleaning of wire values, transitions, the link rule, the default target.

Pure Python, no D1. A decision is an ADR-style record of one question put to the owner; its code is
the ask item's reply_code. docs/api.md has the wire contract.
"""
import re

OPTIONS_MAX = 6
OPTION_MAX = 80
TEXT_MAX = 300
BY_MAX = 100
# Context: why the decision is asked, what its options mean, where it came from. Plain text or light
# Markdown, so line breaks are kept; the source line is one line.
CONTEXT_MAX = 1000
CONTEXT_SOURCE_MAX = 200
# Where a decision was asked (`asked_in`): the kinds of place, and how long its name and reference may be.
ASKED_KINDS = ("orca_chat", "orca_worker", "telegram", "job")
ASKED_NAME_MAX = 120
ASKED_REF_MAX = 100

DECISION_STATUSES = ("open", "answered", "picked_up", "done", "failed", "moot", "expired", "dropped")
INGEST_STATUSES = ("open", "answered", "done", "failed", "moot", "expired", "dropped")
TERMINAL = ("done", "failed", "moot", "expired", "dropped")
# Unanswered closes its asker may reopen (a wrong close undone in the asker's ledger): back to open.
REOPENABLE = ("moot", "expired", "dropped")
ANSWERED_VIA = ("loopboard", "telegram")
LINK_HOW = ("task", "text", "card_id", "pr", "tracker_key", "project", "manual", "none")
EVENT_KINDS = ("decision.created", "decision.linked", "decision.answered", "decision.updated",
               "decision.follow_up", "decision.rejected", "decision.corrected",
               "decision.delivered", "decision.too_late", "decision.picked_up", "decision.done", "decision.failed")

TARGET_RE = re.compile(
    r"thread|kanban:[A-Za-z0-9_.-]{1,64}|paperclip:[A-Za-z0-9_.-]{1,64}|github:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d+")
TASK_ARG_RE = re.compile(r"[A-Z][A-Z0-9]{1,9}-E?\d{1,6}")
PICK_LETTER_RE = re.compile(r"[a-z]{1,2}")
ANSWERED_BY_RE = re.compile(r"(human|agent)(:.+)?", re.DOTALL)

KEY_RE = re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9]{1,9}-E?\d{1,6})(?![A-Za-z0-9_-])")
CARD_RE = re.compile(r"(?<![A-Za-z0-9_])(t_[0-9a-f]{8})(?![A-Za-z0-9_])")
PR_RE = re.compile(r"(?:PR\s*)?#(\d{1,7})(?!\d)")
# An issue named as one ("issue #6", "Issue #6"): the issue step links only a number the text calls an issue.
ISSUE_RE = re.compile(r"\bissues?\s*#(\d{1,7})(?!\d)", re.I)

_TRANSITIONS = {
    "open": ("answered", "moot", "expired", "dropped"),
    "answered": ("done", "failed", "picked_up"),
    "picked_up": ("done", "failed"),
    **{s: ("open",) for s in REOPENABLE},
}


def valid_target(v) -> bool:
    return isinstance(v, str) and TARGET_RE.fullmatch(v) is not None


def transition(current: str, new: str) -> tuple[bool, str]:
    """May a decision move from `current` to `new`? Staying put is fine for a live row; a terminal
    row is never edited (a later fix is a decision.corrected event), except that an unanswered close
    (REOPENABLE) may reopen."""
    if current not in DECISION_STATUSES or new not in DECISION_STATUSES:
        return False, "unknown status"
    if current in TERMINAL:
        if new == current:
            return True, "unchanged"
        if new in _TRANSITIONS.get(current, ()):
            return True, "reopened"
        return False, f"{current} is final"
    if new == current:
        return True, "unchanged"
    if new in _TRANSITIONS.get(current, ()):
        return True, "ok"
    return False, f"{current} cannot move to {new}"


def _cut(text, limit):
    """(text cut to `limit`, whether it was cut); blank is None."""
    if not isinstance(text, str):
        return None, False
    text = text.strip()
    if not text:
        return None, False
    return text[:limit], len(text) > limit


def clean(raw: dict) -> tuple[dict, int]:
    """Lenient wire values: cut or drop, never an error. Returns the cleaned fields (options, pick,
    target, answer, answered_by, outcome_evidence, context, context_source, context_drafted, and `asked`, where
    it was asked; a dropped one is None, options an empty list) and how many values were dropped or cut."""
    dropped = 0
    options = []
    for o in raw.get("options") or []:
        text, cut = _cut(o, OPTION_MAX)
        if text is None or len(options) >= OPTIONS_MAX:
            dropped += 1
            continue
        dropped += cut
        options.append(text)
    pick = raw.get("pick")
    if isinstance(pick, str):
        pick = pick.strip() or None
    if pick is not None and not (pick in options or PICK_LETTER_RE.fullmatch(pick)):
        pick, dropped = None, dropped + 1
    target = raw.get("target")
    if target is not None and not valid_target(target):
        target, dropped = None, dropped + 1
    out = {"options": options, "pick": pick, "target": target}
    for k in ("answer", "outcome_evidence"):
        out[k], cut = _cut(raw.get(k), TEXT_MAX)
        dropped += cut
    by = raw.get("answered_by")
    if by is not None and not (len(by) <= BY_MAX and ANSWERED_BY_RE.fullmatch(by)):
        by, dropped = None, dropped + 1
    out["answered_by"] = by
    # The context, its source line and the drafted mark travel together: no context, none of them.
    context, cut = _cut(raw.get("context"), CONTEXT_MAX)
    dropped += cut
    source, cut = _cut(" ".join(raw["context_source"].split()) if isinstance(raw.get("context_source"), str)
                       else None, CONTEXT_SOURCE_MAX)
    dropped += cut if context is not None else 0
    out["context"] = context
    out["context_source"] = source if context is not None else None
    out["context_drafted"] = bool(raw.get("context_drafted")) if context is not None else False
    out["asked"], n = clean_asked_in(raw.get("asked_in"))
    return out, dropped + n


def clean_asked_in(raw) -> tuple[dict | None, int]:
    """`{"kind", "name", "ref"}` from a wire `asked_in`, or None (with one drop) for an unknown kind; the name
    and the reference cut to their limits (a cut counts as a drop). None, 0 when none was sent."""
    if not raw:
        return None, 0
    if raw.get("kind") not in ASKED_KINDS:
        return None, 1
    name, cut_name = _cut(" ".join(raw["name"].split()) if isinstance(raw.get("name"), str) else None,
                          ASKED_NAME_MAX)
    ref, cut_ref = _cut(raw.get("ref"), ASKED_REF_MAX)
    return {"kind": raw["kind"], "name": name, "ref": ref}, cut_name + cut_ref


def option_index(option, options):
    """Position of an option letter (`a` is the first option) in `options`, or None when `option` is not
    a single letter naming one of the first OPTIONS_MAX options."""
    if not isinstance(option, str) or len(option) != 1 or not PICK_LETTER_RE.fullmatch(option):
        return None
    i = ord(option) - ord("a")
    return i if i < min(len(options), OPTIONS_MAX) else None


def clean_answer_text(text):
    """The trimmed text, or None when it is not a string or blank. Never cut: too long is a refusal."""
    if not isinstance(text, str):
        return None
    return text.strip() or None


def answer_refusal(status, option, text, options):
    """Why an answer is refused, or None when it is allowed. Only an open decision takes an answer. At
    least one of `option` (a letter) and `text` is needed. Text alone is allowed on any decision: with
    options it is the owner's own answer (the "Other" choice), stored as his words with no pick."""
    if status != "open":
        return f"decision is {status}, not open"
    text = clean_answer_text(text)
    if option is None and text is None:
        return "an option or text is required"
    if text is not None and len(text) > TEXT_MAX:
        return f"text is at most {TEXT_MAX} characters"
    if option is None:
        return None
    if not options:
        return "this decision has no options"
    if option_index(option, options) is None:
        return "unknown option"
    return None


def answer_allowed(status, option, text, options) -> bool:
    return answer_refusal(status, option, text, options) is None


def answer_value(option, text, options):
    """The answer to store: the trimmed text when given, else the chosen option's text."""
    text = clean_answer_text(text)
    if text is not None:
        return text
    i = option_index(option, options)
    return options[i] if i is not None else None


def keys_in(text: str) -> list[str]:
    """Loopboard-shaped keys (KEY-n or KEY-En) in the text, once each, in order."""
    return list(dict.fromkeys(KEY_RE.findall(text or "")))


def card_ids_in(text: str) -> list[str]:
    return list(dict.fromkeys(CARD_RE.findall(text or "")))


def pr_numbers_in(text: str) -> list[str]:
    return list(dict.fromkeys(PR_RE.findall(text or "")))


def issue_numbers_in(text: str) -> list[str]:
    return list(dict.fromkeys(ISSUE_RE.findall(text or "")))


def link_for(task_arg, text, known_keys, own_keys=None) -> tuple[str | None, str]:
    """Steps 1 and 2 of the link rule. `known_keys` holds the live task and epic keys of any project
    (the key's prefix says whose it is); `own_keys` those of the decision's own project, when it has one.
    Step 1: the task argument when it names a known key. Step 2: exactly one known key in the text, or,
    when the text names several, exactly one of the decision's own project. Returns (key, "task" |
    "text"), or (None, "none") for no match; the caller goes on with the target, card id, PR and
    tracker key steps, and falls back to "project" when a project is known. Keys that are not known
    count as no match."""
    known = set(known_keys)
    if task_arg is not None and task_arg in known:
        return task_arg, "task"
    hits = [k for k in keys_in(text) if k in known]
    if len(hits) > 1:
        own = set(own_keys or ())
        hits = [k for k in hits if k in own]
    if len(hits) == 1:
        return hits[0], "text"
    return None, "none"


# A target names the item the answer goes to; the link rule links the decision to that item's task.
# The stored link_how is the one of the matching text step for that kind of item (no new value).
TARGET_LINK_HOW = {"kanban": "card_id", "github": "pr", "github-issues": "pr", "paperclip": "tracker_key"}


def target_refs(target) -> list[str]:
    """The stored items (`<source>:<external_id>`) a target may name: a Kanban card, a GitHub pull
    request or issue, a Paperclip issue. [] for `thread` or no target."""
    if not isinstance(target, str) or ":" not in target:
        return []
    kind, ref = target.split(":", 1)
    if kind == "github":
        return [f"github:{ref}", f"github-issues:{ref}"]
    if kind in ("kanban", "paperclip"):
        return [f"{kind}:{ref}"]
    return []


def default_target(open_task_links) -> str:
    """The linked task's single open kanban or GitHub link as a target, else `thread`. Each link is a
    dict with `source` and `external_id`."""
    ours = [i for i in open_task_links if i.get("source") in ("kanban", "github")]
    if len(ours) == 1:
        target = f"{ours[0]['source']}:{ours[0]['external_id']}"
        if valid_target(target):
            return target
    return "thread"
