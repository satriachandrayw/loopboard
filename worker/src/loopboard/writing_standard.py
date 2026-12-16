"""The writing standard for epic and task text (docs/design-writing-standard.md), as checks.

Plain PRD style, written for a person who reads the board, not for the agent doing the run:
- Goal: one short sentence (at most GOAL_WORDS words) on the outcome for the user or the business. An epic's
  goal sentence fits in EPIC_GOAL_CHARS characters, so it shows whole in its board card's 3 lines; a task goal
  keeps its field limit of 100 (source_text.GOAL_MAX).
- Description: the problem, who it is for and what changes, in 2 to 5 short sentences (each at most
  SENTENCE_WORDS words). A `Details:` line may follow the sentences; what sits under it (paths, commands,
  links, numbers the agent needs) is kept as written and not read by the check.
- Done when (`done_when`): 1 to 5 short outcomes that must be true, as bullets, each at most SENTENCE_WORDS
  words.
- One check at the end: the single check that proves it (a test run, a read-back, a page to open), kept as
  the labelled last line of done when (`Check: ...`), so it needs no column of its own.

Each check returns the problems it finds, in plain words ([] when the text meets the standard). Blank text
and the lines the Worker writes itself (`Created from ...`, the automatic done when) are not checked here:
the filing format has its own rules for those. Nothing is refused because of a problem; it is flagged.
"""
from __future__ import annotations

import re

from .model import AUTO_DONE_WHEN
from .source_text import _HEADING, _LIST, _TO_AGENT, _sentences

GOAL_WORDS = 20
# Measured on the board card (17 Dec 2026): its goal box is 218 px wide from 1024 to 1440 and 348 px on a phone;
# every real goal cut to 96 characters fit 3 lines there and the first broke at 97. One character of margin.
EPIC_GOAL_CHARS = 95
SENTENCE_WORDS = 25
DESCRIPTION_SENTENCES = (2, 5)
DONE_OUTCOMES = (1, 5)
_AUTO_DESCRIPTION = ("Created from ", "Migrated from ")
_DETAILS = re.compile(r"^\s*(?:\*\*|__)?details(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*$", re.I | re.M)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
_CUT = ("…", "...")
# The last line of done when that holds the one check: `Check: ...` (what the tools write) or
# `One check at the end: ...`, with an optional bullet and bold marks.
_CHECK = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?(?:one check at the end|check)\s*:\s*(?:\*\*|__)?\s*(\S.*)$",
                    re.I)
CHECK_LABEL = "Check: "
# The standard's start (16 Dec 2026 00:00 WIB, epoch seconds). A task filed before it is not flagged for a
# missing one check at the end: its done when stays as written (the owner's call, 16 Dec 2026).
STANDARD_SINCE = 1797354000


def words(text: str) -> int:
    return len(text.split())


def sentences(text: str) -> list[str]:
    """The text's sentences in order (`e.g.`, versions and URLs do not end one)."""
    return list(_sentences(text or ""))


def split_details(text: str) -> tuple[str, str]:
    """(the prose, what follows a `Details:` line), both stripped; no such line gives (text, "")."""
    text = (text or "").strip()
    m = _DETAILS.search(text)
    if not m:
        return text, ""
    return text[:m.start()].strip(), text[m.end():].strip()


def _structured(text: str) -> bool:
    """Headings, list items, code fences, tables or quotes: agent-log shape, not plain sentences."""
    for line in text.split("\n"):
        s = line.strip()
        if _HEADING.match(line) or _LIST.match(line) or s.startswith(("```", "|", ">")):
            return True
    return False


def goal_problems(goal: str | None, max_chars: int | None = None) -> list[str]:
    """`max_chars`: the goal's character cap (EPIC_GOAL_CHARS for an epic; a task goal is held by its field limit)."""
    g = (goal or "").strip()
    if not g:
        return []
    out = []
    if "\n" in g or _structured(g):
        out.append("a list or heading")
    if g.endswith(_CUT):
        out.append("cut off")
    if _TO_AGENT.search(g):
        out.append("a note to the agent")
    if len(sentences(g)) > 1:
        out.append("more than one sentence")
    if words(g) > GOAL_WORDS:
        out.append(f"over {GOAL_WORDS} words")
    if max_chars is not None and len(g) > max_chars:
        out.append(f"over {max_chars} characters")
    return out


def description_problems(description: str | None) -> list[str]:
    text = (description or "").strip()
    if not text or text.startswith(_AUTO_DESCRIPTION):
        return []
    prose, _ = split_details(text)
    out = []
    if _structured(prose):
        out.append("headings, lists or code")
    if prose.endswith(_CUT) or text.endswith(_CUT):
        out.append("cut off")
    said = sentences(prose)
    low, high = DESCRIPTION_SENTENCES
    if len(said) < low:
        out.append(f"fewer than {low} sentences")
    if len(said) > high:
        out.append(f"more than {high} sentences")
    if any(words(s) > SENTENCE_WORDS for s in said):
        out.append(f"a sentence over {SENTENCE_WORDS} words")
    return out


def split_check(done_when: str | None) -> tuple[str, str | None]:
    """(the outcomes, the one check) of a done when: the check is its labelled last line, else None."""
    text = (done_when or "").strip()
    lines = text.split("\n")
    m = _CHECK.match(lines[-1]) if text else None
    if not m:
        return text, None
    check = m.group(1).strip()
    check = re.sub(r"(?:\*\*|__)$", "", check).strip()
    return "\n".join(lines[:-1]).strip(), check


def _real(done_when: str | None) -> bool:
    text = (done_when or "").strip()
    return bool(text) and text != AUTO_DONE_WHEN


def done_problems(done_when: str | None) -> list[str]:
    if not _real(done_when):
        return []
    outcomes, check = split_check(done_when)
    lines = [ln for ln in outcomes.split("\n") if ln.strip()]
    bullets = [_BULLET.sub("", ln, count=1) for ln in lines if _BULLET.match(ln)]
    out = []
    if len(bullets) < len(lines):
        out.append("not a list")
    low, high = DONE_OUTCOMES
    if not lines:
        out.append("no outcomes")
    elif len(bullets) < low and len(bullets) == len(lines):
        out.append(f"fewer than {low} outcomes")
    if len(bullets) > high:
        out.append(f"more than {high} outcomes")
    if any(words(b) > SENTENCE_WORDS for b in bullets):
        out.append(f"an outcome over {SENTENCE_WORDS} words")
    if check and words(check) > SENTENCE_WORDS:
        out.append(f"the check is over {SENTENCE_WORDS} words")
    return out


def check_missing(done_when: str | None) -> bool:
    """A real done when with no one check at the end."""
    return _real(done_when) and split_check(done_when)[1] is None


def epic_goal(text: str | None) -> str:
    """An epic's goal: the first paragraph of its one text field (`epics.goal`)."""
    return re.split(r"\n\s*\n", (text or "").strip(), maxsplit=1)[0].strip()
