"""A task's goal, description and done when, read from its source's own text (docs/design-source-text.md).

The text is a GitHub issue body, a Kanban card body or an Orca item description, plus an explicit
done-when where the source has one (Orca's done-means). Plain rules, no model:

- done when: the explicit done-when, else a "Done when" / "Acceptance criteria" heading or label (the
  rest of its line, or the lines under it up to a blank line), else the body's checklist (`- [ ] x`).
- goal: the first sentence of a "Goal"/"Summary" heading or label, else of the first prose paragraph
  that is not an attribution line ("Name, 14 Dec 2026: ..."), a "Part of ..." line, a list, a code
  block or a section about reviews, rulings or background.
- description: the body, trimmed, without the done-when block it gave.

Each is cut to the limit a person's edit of the task has (goal 100, description 2000, done when 300).
"""
from __future__ import annotations

import re

GOAL_MAX = 100
DESCRIPTION_MAX = 2000
DONE_WHEN_MAX = 300
# What a connector of an older release sends as the description: not source text.
_DEFAULT = re.compile(r"^(Created|Migrated) from \S+$")

_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_DONE_HEADING = re.compile(r"^(done when|done means|definition of done|acceptance criteria|acceptance|"
                           r"success criteria)\b", re.I)
_GOAL_HEADING = re.compile(r"^(goal|summary|objective)\b", re.I)
# Sections whose prose is not what the work is for.
_SKIP_HEADING = re.compile(r"^(review|round|ruling|hermes ruling|why|context|background|note|scope|files|"
                           r"steps|plan|how|history|links?|refs?|references|send[- ]?back|fix round|changes)\b", re.I)
_LABEL = r"^\s*(?:[-*]\s+)?(?:\*\*|__)?({names})(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*"
_DONE_LABEL = re.compile(_LABEL.format(names="done when|done means|definition of done|acceptance criteria"), re.I)
_GOAL_LABEL = re.compile(_LABEL.format(names="goal|summary"), re.I)
_ATTRIBUTION = re.compile(r"^[^\n:]{0,80}\b\d{1,2} [A-Z][a-z]{2,8} \d{4}\b[^\n:]*:")
_META = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?[A-Z][\w /.()-]{0,30}:(?:\*\*)?(?:\s|$)")
_LIST = re.compile(r"^\s*(?:[-*+]|(?:\*\*)?\d+[.)](?:\*\*)?)\s+")
_CHECK = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s+(.+?)\s*$")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_NOT_AN_END = ("e.g", "i.e", "vs", "cf", "approx")


def _clean(text: str | None) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _cut_words(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    space = head.rfind(" ")
    if space > limit // 2:
        head = head[:space]
    return head.rstrip(" ,;:-") + "…"


def _cut_lines(text: str, limit: int) -> str:
    """Whole lines while they fit, then `- …`; one long line is cut at a word."""
    if len(text) <= limit:
        return text
    lines = text.split("\n")
    out: list[str] = []
    for line in lines:
        if len("\n".join([*out, line, "- …"])) > limit:
            break
        out.append(line)
    if not out:
        return _cut_words(lines[0], limit)
    return "\n".join([*out, "- …"])


def _cut_description(text: str) -> str:
    if len(text) <= DESCRIPTION_MAX:
        return text
    head = text[:DESCRIPTION_MAX - 1]
    brk = head.rfind("\n")
    if brk > DESCRIPTION_MAX * 3 // 4:
        return head[:brk].rstrip() + "\n…"
    return _cut_words(text, DESCRIPTION_MAX)


def _first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(?:>\s*)+", "", text).replace("**", "")
    for m in _SENTENCE_END.finditer(text):
        word = text[:m.start()].rsplit(" ", 1)[-1].lower()
        if word.rstrip(".") in _NOT_AN_END or word in _NOT_AN_END or text[:m.start()].strip().isdigit():
            continue
        return _cut_words(text[:m.end()], GOAL_MAX)
    return _cut_words(text, GOAL_MAX)


def _blocks(lines: list[str]) -> list[tuple[int, int]]:
    """(start, end) line ranges of blank-line separated paragraphs; a heading is its own block and a
    fenced code block is one block."""
    out, i, n = [], 0, len(lines)
    while i < n:
        if not lines[i].strip():
            i += 1
            continue
        if _HEADING.match(lines[i]):
            out.append((i, i + 1))
            i += 1
            continue
        start = i
        if lines[i].lstrip().startswith("```"):
            i += 1
            while i < n and not lines[i].lstrip().startswith("```"):
                i += 1
            out.append((start, min(i + 1, n)))
            i += 1
            continue
        while i < n and lines[i].strip() and not _HEADING.match(lines[i]):
            i += 1
        out.append((start, i))
    return out


def _unbox(text: str) -> str:
    """`- [ ] x` and `- [x] x` lines as `- x`."""
    return "\n".join(f"- {m.group(1)}" if (m := _CHECK.match(line)) else line for line in text.split("\n"))


def _done_when(lines: list[str]) -> tuple[str | None, tuple[int, int] | None]:
    """The done-when text (checkboxes as plain list items) and the line range it took from the body."""
    text, taken = _done_when_raw(lines)
    return (_unbox(text) if text else text), taken


def _done_when_raw(lines: list[str]) -> tuple[str | None, tuple[int, int] | None]:
    for i, line in enumerate(lines):
        h = _HEADING.match(line)
        if h and _DONE_HEADING.match(h.group(2)):
            end = i + 1
            while end < len(lines) and not _HEADING.match(lines[end]):
                end += 1
            text = _clean("\n".join(lines[i + 1:end]))
            if text:
                return text, (i, end)
    for i, line in enumerate(lines):
        m = _DONE_LABEL.match(line)
        if m:
            end = i + 1
            while end < len(lines) and lines[end].strip() and not _HEADING.match(lines[end]):
                end += 1
            text = _clean("\n".join([line[m.end():], *lines[i + 1:end]]))
            if text:
                return text, (i, end)
    checks = [m.group(1) for line in lines if (m := _CHECK.match(line))]
    if checks:
        return "\n".join(f"- {c}" for c in checks), None
    return None, None


def _goal(lines: list[str], taken: tuple[int, int] | None) -> str | None:
    for i, line in enumerate(lines):
        h = _HEADING.match(line)
        if h and _GOAL_HEADING.match(h.group(2)):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and not _HEADING.match(lines[j]):
                para = []
                while j < len(lines) and lines[j].strip() and not _HEADING.match(lines[j]):
                    para.append(lines[j])
                    j += 1
                return _first_sentence(" ".join(para))
    for line in lines:
        m = _GOAL_LABEL.match(line)
        if m and line[m.end():].strip():
            return _first_sentence(line[m.end():])
    skipping = False
    for start, end in _blocks(lines):
        if taken and taken[0] <= start < taken[1]:
            continue
        first = lines[start]
        h = _HEADING.match(first)
        if h:
            skipping = bool(_SKIP_HEADING.match(h.group(2)) or _DONE_HEADING.match(h.group(2)))
            continue
        if skipping or first.lstrip().startswith(("```", ">", "|")) or _ATTRIBUTION.match(first) \
                or first.strip().startswith("Part of "):
            continue
        # Label lines (`Status: ...`) and list items before the prose are not what the work is for.
        para = lines[start:end]
        while para and (_LIST.match(para[0]) or _META.match(para[0])):
            para = para[1:]
        if para and not para[0].lstrip().startswith(("```", ">", "|")):
            return _first_sentence(" ".join(para))
    return None


def task_text(body: str | None, done_means: str | None = None) -> dict | None:
    """{"goal", "description", "done_when"} read from the source's text (a value is None when the text
    has none), or None when there is no usable text at all."""
    body = _clean(body)
    if _DEFAULT.match(body):
        body = ""
    explicit = _clean(done_means) or None
    lines = body.split("\n") if body else []
    done, taken = (explicit, None) if explicit else _done_when(lines)
    goal = _goal(lines, taken) if lines else None
    rest = lines[:taken[0]] + lines[taken[1]:] if taken else lines
    description = _clean("\n".join(rest)) or None
    out = {"goal": goal or None,
           "description": _cut_description(description) if description else None,
           "done_when": _cut_lines(done, DONE_WHEN_MAX) if done else None}
    return out if any(out.values()) else None
