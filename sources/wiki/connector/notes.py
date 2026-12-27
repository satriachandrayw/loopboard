"""Reads each project's page in the owner's wiki: what the project is, and what is known about it. It only reads.

A project's page is `<wiki>/<hubs_dir>/<Name>.md`; the config maps the page's name to the project's key. Two things are taken:
- the summary: the first paragraph under the `# Title`, as plain text;
- the topics: the `- [[Topic]]` lines of its `## Topics` section, each with the words after the link. A topic without words
  gets the first sentence of its own page's `## What it is`.
The summary is sent only when the page lists a topic: without one the board says that there is no context yet.

A project whose page or topic page cannot be read is left out whole, with the reason, and the board keeps what it has. A
folder that cannot be read never looks like an empty one.
"""
import os
import re
import stat
from pathlib import Path

from talk import SourceFailed

SUMMARY_MAX, LINE_MAX, NAME_MAX, TOPICS_MAX = 600, 300, 200, 30
KEY = re.compile(r"[A-Z][A-Z0-9]{1,9}")

_FRONTMATTER = re.compile(r"\A---\s*\n.*?\n---\s*(?:\n|\Z)", re.S)
_H1 = re.compile(r"^#\s+\S")
_HEADING = re.compile(r"^#{1,6}\s")
_TOPICS = re.compile(r"^##\s+Topics\b", re.I)
_WHAT_IT_IS = re.compile(r"^##\s+What it is\s*$", re.I)
_TOPIC = re.compile(r"^[-*]\s+\[\[([^\]]+?)\]\](.*)$")
_LEAD = re.compile(r"^\s*(?:[:\-–—]\s*)?")
_WIKILINK = re.compile(r"\[\[([^\]|]+?)(?:\|([^\]]+))?\]\]")
_MARKS = ((re.compile(r"\[([^\]]+)\]\([^)]*\)"), 1), (re.compile(r"`([^`]*)`"), 1), (re.compile(r"(\*\*|__)(.+?)\1"), 2),
          (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), 1))
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_NOT_AN_END = {"e.g.", "i.e.", "etc.", "vs.", "cf.", "approx.", "no."}


class Unreadable(Exception):
    """This project cannot be read whole."""


def plain(text: str) -> str:
    """Markdown as plain words: a wiki link shows its other name or the note's, and the marks go."""
    text = _WIKILINK.sub(lambda m: m[2] or m[1].split("#", 1)[0].rsplit("/", 1)[-1], text)
    for mark, keep in _MARKS:
        text = mark.sub(rf"\{keep}", text)
    return " ".join(text.split())


def cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,;:-–—") + "…"


def _lines(text: str) -> list[str]:
    return _FRONTMATTER.sub("", text, count=1).splitlines()


def _after(lines: list[str], heading: re.Pattern) -> list[str] | None:
    return next((lines[i + 1:] for i, line in enumerate(lines) if heading.match(line)), None)


def _paragraph(lines: list[str]) -> str:
    out = []
    for line in lines:
        if _HEADING.match(line) or not line.strip():
            if out or line.strip():
                break
            continue
        out.append(line.strip())
    return " ".join(out)


def parse_page(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(summary, [(topic, its words)]) of a project's page; '' for what is not there."""
    lines = _lines(text)
    summary = cut(plain(_paragraph(_after(lines, _H1) or [])), SUMMARY_MAX)
    topics = []
    for line in _after(lines, _TOPICS) or []:
        if _HEADING.match(line):
            break
        if m := _TOPIC.match(line):
            if name := m[1].split("|", 1)[0].split("#", 1)[0].strip():
                topics.append((name, cut(plain(_LEAD.sub("", m[2], count=1)), LINE_MAX)))
    return summary, topics[:TOPICS_MAX]


def what_it_is(text: str) -> str:
    """The first sentence of a topic page's `## What it is`, or ''."""
    words = plain(_paragraph(_after(_lines(text), _WHAT_IT_IS) or []))
    for m in _SENTENCE_END.finditer(words):
        if words[:m.end()].rsplit(" ", 1)[-1].lower() not in _NOT_AN_END:
            return cut(words[:m.end()], LINE_MAX)
    return cut(words, LINE_MAX)


def _is_file(path: Path) -> bool:
    """Whether it is there. Not being allowed to look is not the same as not there."""
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError) as e:
        raise Unreadable(f"cannot look for {path.name}: {getattr(e, 'strerror', None) or 'not a usable name'}") from None


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise Unreadable(f"{path.name} is not readable text") from None
    except OSError as e:
        raise Unreadable(f"cannot read {path.name}: {e.strerror or type(e).__name__}") from None


class Wiki:
    def __init__(self, root: Path, hubs_dir: str):
        self.root, self.hubs = root, root / hubs_dir
        self._index: dict[str, list[str]] | None = None
        self._closed: list[str] = []  # folders that could not be read

    def pages(self) -> dict[str, Path]:
        """Every project page by its name, without case, spaces, `-` and `_`."""
        try:
            with os.scandir(self.hubs) as found:
                names = sorted(e.name for e in found if e.name.endswith(".md"))
        except OSError as e:
            raise SourceFailed(f"the folder with the project pages cannot be read: {e.strerror or type(e).__name__}") from None
        return {normal(n[:-3]): self.hubs / n for n in names}

    def find(self, topic: str) -> str | None:
        """A topic's page, the way the wiki resolves a bare link: `topics/<Topic>.md`, else the shortest path of that name."""
        if "/" in topic:
            path = topic.strip("/") + ".md"
            return path if ".." not in path.split("/") and _is_file(self.root / path) else None
        if _is_file(self.root / "topics" / f"{topic}.md"):
            return f"topics/{topic}.md"
        hits = self._all().get(topic.casefold())
        if self._closed:  # the page, or a better one, may be in there
            raise Unreadable(f"the folder {self._closed[0]} cannot be read, so the page of a topic cannot be found")
        return min(hits, key=lambda p: (p.count("/"), p)) if hits else None

    def _all(self) -> dict[str, list[str]]:
        if self._index is None:
            self._index = {}
            for folder, inside, files in os.walk(self.root, onerror=lambda e: self._closed.append(Path(e.filename).name)):
                inside[:] = sorted(d for d in inside if not d.startswith("."))
                for f in files:
                    if f.endswith(".md"):
                        self._index.setdefault(f[:-3].casefold(), []).append((Path(folder) / f).relative_to(self.root).as_posix())
        return self._index


def normal(name: str) -> str:
    return re.sub(r"[\s_-]+", "", name).lower()


def _record(wiki: Wiki, name: str, key: str, page: Path) -> dict:
    summary, listed = parse_page(_text(page))
    topics = []
    for topic, line in listed:
        at = wiki.find(topic)
        line = line or (what_it_is(_text(wiki.root / at)) if at else "")
        topics.append({"name": topic.rsplit("/", 1)[-1][:NAME_MAX], **({"page": at} if at else {}), **({"line": line} if line else {})})
    context = {"page": page.relative_to(wiki.root).as_posix()}
    if topics:
        context |= {**({"summary": summary} if summary else {}), "topics": topics}
    return {"id": key, "kind": "context", "title": name[:300], "project": key, "context": context}


def read(root: Path, projects: dict[str, str], hubs_dir: str = "projects") -> tuple[list[dict], dict[str, str], bool]:
    """(records, {project key: why it could not be read}, True). One record per project that has a page, under the project's key.
    A project without a page has no record. Raises SourceFailed when the wiki itself cannot be read."""
    if not root.is_dir():
        raise SourceFailed("the wiki folder cannot be read")
    wiki = Wiki(root, hubs_dir)
    pages = wiki.pages()
    mine = {key: (name, pages[normal(name)]) for name, key in projects.items() if normal(name) in pages}
    if not mine:
        raise SourceFailed("the wiki has none of the project pages")
    records, unread = [], {}
    for key, (name, page) in mine.items():
        try:
            records.append(_record(wiki, name, key, page))
        except Unreadable as e:
            unread[key] = str(e)
    return records, unread, True
