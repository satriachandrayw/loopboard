"""Project context from the owner's wiki (issue #42): each project's hub note and its topic pages.

A hub is `<wiki>/<hubs_dir>/<Name>.md`, mapped to a Loopboard project by `[wiki.projects]` (hub name to
project key; case, spaces, `-` and `_` ignored, as `[asks.projects]` does). From a hub the connector copies
only two things:

- the summary: the first paragraph under the `# Title`, as plain text;
- the topics: the top-level `- [[Topic]]` lines of its `## Topics` section (`## Topics (what is true
  today)`), each with the one-liner written after the link. A topic with no one-liner takes the first
  sentence of its own page's `## What it is` section; a page without that section gives no line.

A topic resolves to `topics/<Topic>.md` when that file exists, else to the first note of that name anywhere
in the wiki (Obsidian's own rule for a bare link); a topic with no page yet is sent with no path. Paths are
relative to the wiki folder, the same form as an epic's note doc links, so the web builds both Obsidian deep
links with one function. The summary is sent only when the hub lists at least one topic: a project whose
hub has no Topics list (or no hub) shows "no context yet".
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .contract import ConfigError, SourceError
from .routing import normalise
from .runs import Skips

SUMMARY_MAX = 600
LINE_MAX = 300
NAME_MAX = 200
TOPICS_MAX = 30

_FRONTMATTER = re.compile(r"\A---\s*\n.*?\n---\s*(?:\n|\Z)", re.S)
_H1 = re.compile(r"^#\s+\S")
_HEADING = re.compile(r"^#{1,6}\s")
_TOPICS = re.compile(r"^##\s+Topics\b", re.I)
_WHAT_IT_IS = re.compile(r"^##\s+What it is\s*$", re.I)
_TOPIC_ITEM = re.compile(r"^[-*]\s+\[\[([^\]]+?)\]\](.*)$")
_LEAD = re.compile(r"^\s*(?:[:\-–—]\s*)?")
_WIKILINK = re.compile(r"\[\[([^\]|]+?)(?:\|([^\]]+))?\]\]")
_MDLINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_EMPH = re.compile(r"(\*\*|__)(.+?)\1")
_ITALIC = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")
_CODE = re.compile(r"`([^`]*)`")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_ABBREV = {"e.g.", "i.e.", "etc.", "vs.", "cf.", "approx.", "no."}


class Hub:
    """A parsed hub note: `summary` (plain text or None) and `topics` (None when there is no Topics section,
    else a list of (topic name, one-liner or None))."""

    def __init__(self, summary: str | None, topics: list[tuple[str, str | None]] | None):
        self.summary = summary
        self.topics = topics


def plain(text: str) -> str:
    """Markdown inline text as plain words: wiki links show their alias or note name, markdown links their
    text; bold, italics and code marks go; whitespace collapses."""
    def wl(m):
        target, alias = m.group(1), m.group(2)
        return alias or target.split("#", 1)[0].rsplit("/", 1)[-1]
    text = _WIKILINK.sub(wl, text)
    text = _MDLINK.sub(r"\1", text)
    text = _CODE.sub(r"\1", text)
    text = _EMPH.sub(r"\2", text)
    text = _ITALIC.sub(r"\1", text)
    return " ".join(text.split())


def cut(text: str | None, n: int) -> str | None:
    """`text` cut to at most `n` characters at a word, ending in `…`; None for empty text."""
    if not text:
        return None
    if len(text) <= n:
        return text
    head = text[:n - 1]
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,;:-–—") + "…"


def _body(text: str) -> list[str]:
    return _FRONTMATTER.sub("", text, count=1).splitlines()


def _paragraph(lines: list[str], start: int) -> str | None:
    """The first paragraph at or after `start`: its lines joined, up to a blank line or a heading."""
    i = start
    while i < len(lines) and not lines[i].strip():
        i += 1
    out = []
    while i < len(lines) and lines[i].strip() and not _HEADING.match(lines[i]):
        out.append(lines[i].strip())
        i += 1
    return " ".join(out) or None


def parse_hub(text: str) -> Hub:
    lines = _body(text)
    summary = None
    for i, ln in enumerate(lines):
        if _H1.match(ln):
            para = _paragraph(lines, i + 1)
            summary = cut(plain(para), SUMMARY_MAX) if para else None
            break
    topics = None
    for i, ln in enumerate(lines):
        if _TOPICS.match(ln):
            topics = []
            for item in lines[i + 1:]:
                if _HEADING.match(item):
                    break
                m = _TOPIC_ITEM.match(item)
                if not m:
                    continue
                name = m.group(1).split("|", 1)[0].split("#", 1)[0].strip()
                if not name:
                    continue
                line = cut(plain(_LEAD.sub("", m.group(2), count=1)), LINE_MAX)
                topics.append((name, line))
            break
    return Hub(summary, topics)


def first_sentence(text: str) -> str:
    for m in _SENTENCE_END.finditer(text):
        word = text[:m.end()].rsplit(" ", 1)[-1].lower()
        if word in _ABBREV:
            continue
        return text[:m.end()]
    return text


def what_it_is(text: str) -> str | None:
    """The first sentence of a topic page's `## What it is` section, as plain text; None without one."""
    lines = _body(text)
    for i, ln in enumerate(lines):
        if _WHAT_IT_IS.match(ln):
            para = _paragraph(lines, i + 1)
            return cut(first_sentence(plain(para)), LINE_MAX) if para else None
    return None


class _Notes:
    """Finds a note by name the way Obsidian resolves a bare `[[Name]]` link: `topics/<Name>.md` first, else
    the shortest path of a note with that name anywhere in the wiki (hidden folders skipped)."""

    def __init__(self, root: Path):
        self.root = root
        self._index: dict[str, list[str]] | None = None

    def _all(self) -> dict[str, list[str]]:
        if self._index is None:
            self._index = {}
            for d, dirs, files in os.walk(self.root):
                dirs[:] = sorted(x for x in dirs if not x.startswith("."))
                for f in files:
                    if f.endswith(".md"):
                        rel = (Path(d) / f).relative_to(self.root).as_posix()
                        self._index.setdefault(f[:-3].casefold(), []).append(rel)
        return self._index

    def find(self, name: str) -> str | None:
        if "/" in name:
            rel = name.strip("/") + ".md"
            return rel if ".." not in rel.split("/") and (self.root / rel).is_file() else None
        if (self.root / "topics" / f"{name}.md").is_file():
            return f"topics/{name}.md"
        hits = self._all().get(name.casefold())
        return min(hits, key=lambda p: (p.count("/"), p)) if hits else None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # never half a note: it would replace the context the board holds
        raise SourceError(f"{path.name} is not readable text") from None
    except OSError as e:
        raise SourceError(f"cannot read {path.name}: {e.strerror or e}") from None


def collect(root, projects: dict[str, str], *, hubs_dir: str = "projects", skips: Skips | None = None) -> list[dict]:
    """One context per mapped hub, in the map's order: `{project_key, hub, summary, topics}`. A hub that cannot be
    read is noted in `skips` and not sent, so the board keeps the context it has."""
    skips = Skips() if skips is None else skips
    root = Path(root)
    if not root.is_dir():
        raise SourceError("the wiki folder does not exist")
    keys = list(projects.values())
    if len(set(keys)) != len(keys):
        raise ConfigError("[wiki.projects] maps two hubs to one project")
    hub_dir = root / hubs_dir
    hubs = {normalise(p.stem): p for p in sorted(hub_dir.glob("*.md"))} if hub_dir.is_dir() else {}
    notes = _Notes(root)
    out = []
    for name, key in projects.items():
        path = hubs.get(normalise(name))
        if path is None:
            out.append({"project_key": key, "hub": None, "summary": None, "topics": []})
            continue
        try:
            hub = parse_hub(_read(path))
        except SourceError as e:
            skips.add(key, e)
            continue
        topics = []
        for topic, line in (hub.topics or [])[:TOPICS_MAX]:
            rel = notes.find(topic)
            if line is None and rel is not None:
                try:
                    line = what_it_is((root / rel).read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    line = None
            topics.append({"name": topic.rsplit("/", 1)[-1][:NAME_MAX], "path": rel, "line": line})
        out.append({"project_key": key, "hub": path.relative_to(root).as_posix(),
                    "summary": hub.summary if topics else None, "topics": topics})
    skips.require(len(out))
    return out
