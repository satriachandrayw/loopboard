"""The plain-line rule (docs/design-task-page-f.md, Part A, Plain lines): what the connectors send as a runner's
progress line. A runner writes one plain sentence for the owner first; this rule cleans the rest:

1. take the first paragraph (up to the first blank line), drop markdown emphasis (`**`, `__`) and leading `#`, `>`
   and `-`, and join its lines with a space;
2. remove links with the brackets around them, ` as <hash>` and ` at <hash>`, whole UUIDs (never a piece of one), bare
   hex hashes (7 to 40 characters with a digit), `ctx_<hex>`-style tokens, and `<hh:mm> UTC` times;
3. keep the first sentence (up to `. `, `! ` or `? `; a full stop after `e.g`, `i.e`, `etc`, `vs`, `approx`, `cf` or
   a single capital letter, as in an initial, does not end it);
4. cut it to 140 characters at a word boundary with `…`.

A line that follows the contract passes through unchanged; None when nothing is left.
"""
from __future__ import annotations

import re

MAX = 140

_LEAD = re.compile(r"^\s*(?:[#>]+\s*|-\s+)*")
_EMPHASIS = re.compile(r"\*\*|__")
_MD_LINK = re.compile(r"\[([^\]\n]*)\]\([^)\s]*\)")
_URL = r"(?:https?://|www\.)[^\s)\]>]+"
# A link with the brackets around it: `(https://…)`, `[https://…]`, `<https://…>`, else a bare link.
_LINK = re.compile(rf"\s*[(\[<]\s*{_URL}\s*[)\]>]|\s*{_URL}")
_HEX = r"(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}"
_AS_HASH = re.compile(rf"\s+(?:as|at)\s+{_HEX}\b")
_HASH = re.compile(rf"\s*\b{_HEX}\b")
# A whole UUID (8-4-4-4-12 hex, either case): removed before the hash rule, which would leave its 4-digit parts.
_UUID = re.compile(r"\s*\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_TOKEN = re.compile(r"\s*\b[a-z]{2,10}_[0-9a-f]{6,}\b")
_UTC = re.compile(r"(?:\s+at)?\s*\b\d{1,2}:\d{2}(?::\d{2})?\s*UTC\b")
_EMPTY_BRACKETS = re.compile(r"\s*(?:\(\s*\)|\[\s*\])")
_SPACE_BEFORE = re.compile(r"\s+([,.;:!?)])")
_SENTENCE = re.compile(r"[.!?](?=\s)")
# A full stop after one of these words, or after a single capital letter (an initial, `J. Doe`), does not end the
# sentence. A short fixed list; `?` and `!` always end it.
_ABBREVIATIONS = ("e.g", "i.e", "etc", "vs", "approx", "cf")
_WORD_BEFORE = re.compile(r"[^\s(\[\"']*$")


def _not_an_end(before: str) -> bool:
    m = _WORD_BEFORE.search(before)  # always matches (it may match nothing)
    word = m.group() if m else ""
    return word.lower() in _ABBREVIATIONS or (len(word) == 1 and word.isupper())


def _sentence_end(s: str) -> int | None:
    """Where the first sentence ends (just after its `.`, `!` or `?`), or None when it runs to the end."""
    for m in _SENTENCE.finditer(s):
        if m.group() == "." and _not_an_end(s[:m.start()]):
            continue
        return m.end()
    return None


def _first_paragraph(text: str) -> str:
    para = re.split(r"\n\s*\n", text.strip(), maxsplit=1)[0]
    lines = [_LEAD.sub("", ln) for ln in para.splitlines()]
    return " ".join(ln.strip() for ln in lines if ln.strip())


def plain_text(text) -> str | None:
    """Rules 1 and 2 alone: the first paragraph, cleaned, with all its sentences."""
    if not isinstance(text, str):
        return None
    s = _EMPHASIS.sub("", _first_paragraph(text))
    s = _MD_LINK.sub(r"\1", s)
    for rx in (_LINK, _AS_HASH, _UUID, _TOKEN, _HASH, _UTC):
        s = rx.sub("", s)
    s = _EMPTY_BRACKETS.sub("", s)
    s = _SPACE_BEFORE.sub(r"\1", re.sub(r"\s+", " ", s)).strip()
    s = re.sub(r"^[,;:.\s]+", "", s)
    return s if re.search(r"[A-Za-z0-9]", s) else None


def plain_line(text) -> str | None:
    s = plain_text(text)
    if s is None:
        return None
    end = _sentence_end(s)
    if end is not None:
        s = s[:end]
    if len(s) > MAX:
        cut = s[:MAX].rsplit(" ", 1)[0] if " " in s[:MAX] else s[:MAX]
        s = cut.rstrip(" ,;:-") + "…"
    return s if re.search(r"[A-Za-z0-9]", s) else None
