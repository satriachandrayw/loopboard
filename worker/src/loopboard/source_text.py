"""A task's goal, description and done when, read from its source's own text (docs/design-source-text.md).

The text is a GitHub issue body, a Kanban card body or an Orca item description, plus an explicit
done-when where the source has one (Orca's done-means). Plain rules, no model:

- done when: the explicit done-when, else a "Done when" / "Acceptance criteria" heading or label (the
  rest of its line, or the lines under it up to a blank line), else the body's checklist (`- [ ] x`),
  except in a pull request, whose checklist is its review steps.
- goal: the first usable prose sentence of, in this order: a "Goal"/"Summary"/"Objective" heading or label
  anywhere; the intro (before the first heading, or under a leading `# Title`); a section that says what
  the work is ("What", "Problem", "Proposal", "Bug", "Task", ...); a "Why" section; a "Problem:" label
  anywhere; any other top-level
  section that is not about reviews, rulings, background, scope, tests or the agent's run. Run notes
  (below) never give the goal. A paragraph that opens with a note to the agent ("Your earlier run ...",
  "Same file scope.", "Do not run ...") or with a path alone is not prose, a sentence that only cites a
  ruling ("Approved on 3 Jan 2026 (D-12).") or only places the card ("Part 2 of 3 of ...") gives way to
  the next, and a text with nothing else has no goal. "Part of ..." lines, lists and code are skipped;
  of an attribution line ("Name, 14 Dec 2026: ...") only unquoted words after the colon count. With no body at
  all, the explicit done-when's first usable sentence is the goal (an Orca item with only a done-means).
- description: the body, trimmed, without the done-when block it gave, with the run notes a runner or
  reviewer put on top of a card (review rounds, resume and re-run notes, check fixes, send-backs,
  rulings: RUN_NOTE) moved after the card's own text, so the length cut drops notes, not the brief.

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
# Sections that say what the work is, then sections that say why it is needed.
_WHAT_HEADING = re.compile(r"^(what( happens| is wrong| to build| to do)?|(the )?problem( statement)?|proposal|"
                           r"proposed (change|fix)|(the )?bug|task|user story)\s*(\(.*\))?\s*:?$", re.I)
_WHY_HEADING = re.compile(r"^(why|motivation)\b", re.I)
# A note a runner or reviewer adds to a card after it was written. Its section runs to the next heading
# of the same or a higher level. The Kanban connector keeps the same list (contract.RUN_NOTE).
RUN_NOTE = (r"^(review round|review \d|round \d|send[- ]?back|fix round|resume|re-?run|check fix|"
            r"((owner|hermes|final|hermes final) )?rulings?\b)")
_NOTE_HEADING = re.compile(RUN_NOTE, re.I)
# Sections whose prose is not what the work is for.
_SKIP_HEADING = re.compile(r"^(review|round|ruling|hermes ruling|why|context|background|note|scope|files|"
                           r"steps|plan|how|history|links?|refs?|references|send[- ]?back|fix round|changes|"
                           r"resume|re-?run|check fix|(owner|hermes|final|settled) (rulings?|decisions)|"
                           r"decided|you may|what you may|may not|must not|do not|repo|lane|host rule|"
                           r"hermes does|facts|verified facts|tests?|checks?|(hard )?constraints|(hard )?rules|inputs|"
                           r"workspace|(measured )?baseline|deliverables|report|output|read (first|this)|never|"
                           r"not in (scope|this card)|out of scope|depends on)\b", re.I)
_LABEL = r"^\s*(?:[-*]\s+)?(?:\*\*|__)?({names})(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*"
_DONE_LABEL = re.compile(_LABEL.format(names="done when|done means|definition of done|acceptance criteria|acceptance"), re.I)
_GOAL_LABEL = re.compile(_LABEL.format(names="goal|summary"), re.I)
_PROBLEM_LABEL = re.compile(_LABEL.format(names="problem"), re.I)
_ATTRIBUTION = re.compile(r"^[^\n:]{0,80}\b\d{1,2} [A-Z][a-z]{2,8} \d{4}\b[^\n:]*:")
# A sentence that only cites a ruling or an approval ("The owner's ruling R2 b (2 Jan 2026).", "Approved on
# 3 Jan 2026 (D-12)."): a ruling word, no colon, and few words besides brackets and dates.
_CITATION = re.compile(r"\b(rulings?|approved|picked|decided|chose|decision)\b", re.I)
_CITED = re.compile(r"\([^)]*\)|\b\d{1,2} [A-Z][a-z]{2,8}( \d{4})?\b")
# A sentence that only says where the card sits ("Part 2 of 3 of the search work.", "Card 1 of 3 for the
# lane (plan ...).", "Follow-up to PR #12."): it gives way to the next one, as a citation does.
_PLACEMENT = re.compile(r"^((part|card|slice|step|phase) \S+ (of|for)\b|follow-up (to|from)\b|dispatched by\b)", re.I)
_META = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?[A-Z][\w /.()-]{0,30}:(?:\*\*)?(?:\s|$)")
_BARE_URL = re.compile(r"^\s*<?https?://\S+$")
_LIST = re.compile(r"^\s*(?:[-*+]|(?:\*\*)?\d+[.)](?:\*\*)?)\s+")
# The line that says where the work belongs: `Epic: DEMO-E2`, `**Epic:** DEMO-E2 (Loading)`, `Epic: none`.
_EPIC_LINE = re.compile(r"^[ \t>*_-]*epic[ \t*_]*:[ \t*_]*\[?([A-Z][A-Z0-9]{1,9}-E[0-9]{1,6}|none|no epic)(?![\w-])[^\n]{0,120}$",
                        re.I | re.M)
_CHECK = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s+(.+?)\s*$")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_NOT_AN_END = ("e.g", "i.e", "vs", "cf", "approx")
# A sentence written to the agent about its run, not about what the work is for: one of these phrases
# anywhere, or one of these openings.
_TO_AGENT = re.compile(
    r"\byour (earlier|previous|last|first) (run|attempt)\b|\byour own subagent|\bsubagent workflow\b|"
    r"\b(this|your) worktree\b|\byour base\b|\bkanban_\w+|\bthe latest comment\b|\bnot run in lane\b|"
    r"\b(do not|don't) run (them|it|tests?|anything)\b|\bno heavy commands\b|"
    r"^(same (file )?scope|read (and follow|code only|this|it|`)|(do not|don't|never) (run|push|edit|touch|commit|"
    r"install|merge|change)|no heavy commands|work (in|with|every|through|test-first)|"
    r"keep the (reviewed|approved) (head|work|commits)|hand (it |them )?off|commit as you go|"
    r"write (and update )?tests, don't run|starts? (only )?(after|once)|then (add|run|report|hand|commit|call|`)|"
    r"nothing else (changes|in)|on your base|the lane base|report\b|ci runs\b|only (these|the) files\b|files\b)", re.I)


def _clean(text: str | None) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def same_words(text: str) -> str:
    """The text without case, spacing and markup, to see whether another one holds the same words."""
    return " ".join(re.sub(r"[*_`#>\[\]|]+", " ", text).split()).casefold()


def epics_said(body: str | None) -> set[str]:
    """The epic keys the text's `Epic:` lines name, and "none" for a line that says the work fits no epic."""
    said = (v.upper() for v in _EPIC_LINE.findall(_clean(body)))
    return {"none" if v in ("NONE", "NO EPIC") else v for v in said}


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


def _sentences(text: str):
    """A paragraph's sentences in order; text after the last sentence end is one more."""
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(?:>\s*)+", "", text).replace("**", "")
    start = 0
    for m in _SENTENCE_END.finditer(text):
        word = text[start:m.start()].rsplit(" ", 1)[-1].lower()
        if word.rstrip(".") in _NOT_AN_END or word in _NOT_AN_END or text[start:m.start()].strip().isdigit():
            continue
        yield text[start:m.end()].strip()
        start = m.end()
    if text[start:].strip():
        yield text[start:].strip()


def _first_sentence(text: str) -> str | None:
    """The paragraph's first sentence after any that only cite a ruling, cut to the goal's limit; None when
    it is a note to the agent or a path or code name alone (`src/app.ts`:), since the rest of such a
    paragraph is about the run too."""
    for s in _sentences(text):
        if _TO_AGENT.search(s):
            return None
        if ":" not in s and (_PLACEMENT.match(s) or _CITATION.search(s) and len(
                re.findall(r"[^\W\d_][\w'’-]*", _CITED.sub("", s))) < 6):
            continue
        if len(re.findall(r"[^\W\d_]{2,}", re.sub(r"`[^`]*`|\S*/\S*", "", s))) < 2:
            return None
        return _cut_words(s, GOAL_MAX)
    return None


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


def _name(h: re.Match) -> str:
    """A heading's words without leading numbering or emphasis (`**2. Review round 3**`)."""
    return re.sub(r"^[\W\d_]+", "", h.group(2))


def _sections(lines: list[str]) -> list[tuple[bool, int, int]]:
    """(is_run_note, start, end) line ranges covering the body in order. A run-note section starts at a
    run-note heading and runs to the next heading of the same or a higher level (its sub-headings and
    fenced code stay in it)."""
    out: list[tuple[bool, int, int]] = []
    start, note_level, fenced = 0, None, False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        h = None if fenced else _HEADING.match(line)
        if not h or (note_level is not None and len(h.group(1)) > note_level):
            continue
        if i > start:
            out.append((note_level is not None, start, i))
        start, note_level = i, (len(h.group(1)) if _NOTE_HEADING.match(_name(h)) else None)
    if start < len(lines):
        out.append((note_level is not None, start, len(lines)))
    return out


def _unbox(text: str) -> str:
    """`- [ ] x` and `- [x] x` lines as `- x`."""
    return "\n".join(f"- {m.group(1)}" if (m := _CHECK.match(line)) else line for line in text.split("\n"))


def _done_when(lines: list[str], checklist: bool = True) -> tuple[str | None, tuple[int, int] | None]:
    """The done-when text (checkboxes as plain list items) and the line range it took from the body."""
    text, taken = _done_when_raw(lines, checklist)
    return (_unbox(text) if text else text), taken


def _done_when_raw(lines: list[str], checklist: bool) -> tuple[str | None, tuple[int, int] | None]:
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
    checks = [m.group(1) for line in lines if (m := _CHECK.match(line))] if checklist else []
    if checks:
        return "\n".join(f"- {c}" for c in checks), None
    return None, None


def _prose(lines: list[str], start: int, end: int) -> str | None:
    """The first usable sentence of a paragraph that reads as prose, else None."""
    first = lines[start]
    if first.lstrip().startswith(("```", ">", "|")) or first.strip().startswith("Part of "):
        return None
    if m := _ATTRIBUTION.match(first):
        # "The owner approved on 2 Jan 2026 (thread 12): move the plan into the app." The words after the
        # colon say what the work is; a quoted complaint there does not ('Owner, 2 Jan 2026: "empty cards".').
        rest = " ".join([first[m.end():], *lines[start + 1:end]]).strip()
        if re.search(r"[.!?]\s", first[:m.end()]) or not rest[:1].isalpha():
            return None
        return _first_sentence(rest[:1].upper() + rest[1:])
    # Label lines (`Status: ...`), links alone and list items before the prose are not what the work is for.
    para = lines[start:end]
    while para and (_LIST.match(para[0]) or _META.match(para[0]) or _BARE_URL.match(para[0])):
        para = para[1:]
    if para and not para[0].lstrip().startswith(("```", ">", "|")):
        return _first_sentence(" ".join(para))
    return None


def _goal(lines: list[str], taken: tuple[int, int] | None) -> str | None:
    notes = [(s, e) for is_note, s, e in _sections(lines) if is_note]

    def in_note(i: int) -> bool:
        return any(s <= i < e for s, e in notes)

    for i, line in enumerate(lines):
        h = _HEADING.match(line)
        if h and _GOAL_HEADING.match(_name(h)) and not in_note(i):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and not _HEADING.match(lines[j]):
                para = []
                while j < len(lines) and lines[j].strip() and not _HEADING.match(lines[j]):
                    para.append(lines[j])
                    j += 1
                if goal := _first_sentence(" ".join(para)):
                    return goal
    for i, line in enumerate(lines):
        m = _GOAL_LABEL.match(line)
        if m and line[m.end():].strip() and not in_note(i) and (goal := _first_sentence(line[m.end():])):
            return goal
    blocks = [(s, e) for s, e in _blocks(lines) if not in_note(s) and not (taken and taken[0] <= s < taken[1])]
    # The intro: prose before the first heading, or under a leading `# Title`, up to the next heading.
    for n, (start, end) in enumerate(blocks):
        if h := _HEADING.match(lines[start]):
            if n or len(h.group(1)) > 1:
                break
        elif goal := _prose(lines, start, end):
            return goal
    # A section that says what the work is, else one that says why, anywhere: its first prose.
    for wanted in (_WHAT_HEADING, _WHY_HEADING):
        under = False
        for start, end in blocks:
            if h := _HEADING.match(lines[start]):
                under = bool(wanted.match(_name(h)))
            elif under and (goal := _prose(lines, start, end)):
                return goal
    for start, end in blocks:
        for line in lines[start:end]:
            if (m := _PROBLEM_LABEL.match(line)) and (goal := _first_sentence(line[m.end():])):
                return goal
    skipping = False
    for start, end in blocks:
        if h := _HEADING.match(lines[start]):
            skipping = bool(_SKIP_HEADING.match(_name(h)) or _DONE_HEADING.match(h.group(2))
                            or len(h.group(1)) > 2)
        elif not skipping and (goal := _prose(lines, start, end)):
            return goal
    return None


def _brief_first(lines: list[str]) -> list[str]:
    """The body with its run-note sections moved after the card's own text, each group in its order."""
    sections = _sections(lines)
    if not any(is_note for is_note, _, _ in sections):
        return lines
    own = [ln for is_note, s, e in sections if not is_note for ln in [*lines[s:e], ""]]
    notes = [ln for is_note, s, e in sections if is_note for ln in [*lines[s:e], ""]]
    return own + notes


def task_text(body: str | None, done_means: str | None = None, *, checklist: bool = True) -> dict | None:
    """{"goal", "description", "done_when"} read from the source's text (a value is None when the text
    has none), or None when there is no usable text at all. `checklist` False: the body's checklist is not
    the done when (a pull request's lists its review steps)."""
    body = _clean(_EPIC_LINE.sub("", _clean(body)))  # the board shows the epic itself
    if _DEFAULT.match(body):
        body = ""
    explicit = _clean(done_means) or None
    lines = body.split("\n") if body else []
    done, taken = (explicit, None) if explicit else _done_when(lines, checklist)
    # An item with no body but its own done-means (an Orca item with no description): the done-means is the only
    # text its owner wrote about the outcome, so its first usable sentence is the goal too.
    goal = _goal(lines, taken) if lines else (_first_sentence(explicit) if explicit else None)
    rest = lines[:taken[0]] + lines[taken[1]:] if taken else lines
    description = _clean("\n".join(_brief_first(rest))) or None
    out = {"goal": goal or None,
           "description": _cut_description(description) if description else None,
           "done_when": _cut_lines(done, DONE_WHEN_MAX) if done else None}
    return out if any(out.values()) else None
