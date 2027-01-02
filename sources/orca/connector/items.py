"""Reads every bot's items and makes the records of them (docs/contract.md): one for each item, and one for each run of an agent on it.

An item's number is shared by all bots of the computer and stays when the item goes to another bot, so it is the record's id: `103`,
and `103/ctx_ab12` for a run. People know it as `<bot>#103`; that name goes along as `shown_as`.

One listing covers all bots. When one of them cannot be read, the listing is not complete, so nothing at all is closed in that run:
an item that is missing from the others may just have gone to the one that cannot be read."""
import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import history
from cli import Failed, Gone
from history import DCODE, cut, iso, part
from memory import Memory
from plainline import plain_line, plain_text
from settings import route
from talk import SourceFailed

# Orca's state of an item -> (the board's, who has the next step).
STATE = {"planned": ("todo", "bot"), "in_progress": ("in_progress", "worker"), "waiting": ("in_progress", "source"),
         "needs_you": ("blocked", "human"), "done": ("done", None), "canceled": ("canceled", None)}
RUN = {"working": "in_progress", "completed": "done", "failed": "canceled", "stopped": "canceled"}
MISSING_MAX = 10  # items missing from the lists that are asked for one by one
FAILED_MAX = 20  # reads about single records that may fail before the source itself counts as failing
LINKS_MAX, NAMES_MAX, LISTED_MAX = 50, 15, 5000
LIFE_EVERY = 20 * 60  # seconds between two signs of life of an agent that goes on working; the board needs one an hour
_KEY = re.compile(r"^\s*\[([A-Z][A-Z0-9]{1,9}-(?:E[0-9]+|[0-9]+))\]\s*(.+)$", re.S)
_GITHUB = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)(?:/|$)")
_ISSUE = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)/issues/([0-9]+)(?:[/?#].*)?$")
_PULL = re.compile(r"^([\w.-]+/[\w.-]+)#([0-9]+)$")
_REMOTE = re.compile(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")
_TASK_PAGE = re.compile(r"/(?:#/task|tasks)/([A-Z][A-Z0-9]{1,9}-[0-9]{1,6})(?:/.*)?")
_AGO = re.compile(r"([0-9]{1,6})([mhd]) ago")
_UNIT = {"m": 60, "h": 3600, "d": 86400}
MALFORMED = (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError)


class Unreadable(Exception):
    """This item cannot be read whole."""


@dataclass(frozen=True)
class Bot:
    folder: str
    id: str
    name: str
    prefix: str  # its name in the ids people see. It comes from the folder, which stays when the bot is renamed


@dataclass
class Found:
    """What one run read."""
    records: list[dict] = field(default_factory=list)
    earlier: dict[str, list[dict]] = field(default_factory=dict)  # id -> the same record with older lines, to send before it
    unread: dict[str, str] = field(default_factory=dict)  # id -> why
    quiet: set[str] = field(default_factory=set)  # ids Orca has only the number of: they stay as they are, and nobody is told
    skipped: dict[str, str] = field(default_factory=dict)  # what else could not be read, by name
    complete: bool = True
    states: dict[str, dict] = field(default_factory=dict)  # item number -> its history's new state
    fresh: set[str] = field(default_factory=set)  # items whose history was read in this run
    life: dict[str, dict] = field(default_factory=dict)
    by_bot: dict[str, list[str]] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)  # bot -> its name in Orca
    items: dict[str, dict] = field(default_factory=dict)  # every item Orca listed, as it came: for commands.py
    bots: dict[str, Bot] = field(default_factory=dict)  # item number -> its bot

    @property
    def shown(self) -> dict[str, str]:
        return {r["id"]: r["shown_as"] for r in self.records}


def bots(root: Path, prefixes: dict[str, str]) -> tuple[list[Bot], list[str]]:
    """(the bots, the folders of those that cannot be used). A folder without a bot.json is no bot."""
    try:
        folders = sorted((p.parent for p in root.glob("*/bot.json")), key=lambda f: (f.name not in prefixes, f.name))
    except OSError:
        folders = []
    if not folders:
        raise SourceFailed("the folder with Orca's bots has none")
    out, broken = [], []
    for f in folders:
        try:
            d = json.loads((f / "bot.json").read_text(encoding="utf-8"))
            bid, name = d["id"], str(d.get("name") or f.name)
            if not isinstance(bid, str) or not bid:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            broken.append(f.name)
            continue
        if any(b.id == bid for b in out):
            continue  # a copy of a bot's folder
        prefix = prefixes.get(f.name) or re.sub(r"[^a-z0-9._-]+", "-", f.name.lower()).strip("-._")[:32]
        if not prefix or any(b.prefix == prefix for b in out):
            broken.append(f.name)
            continue
        out.append(Bot(f.name, bid, name, prefix))
    return out, broken


# --- what an item links ---

def _links(raw) -> list[dict]:
    return raw.get("links") or []


def _runs(raw) -> list[dict]:
    return [x for x in _links(raw) if x.get("kind") == "dispatch" and x.get("ref")]


def _web(raw) -> list[str]:
    """The web addresses it links. One is stored as a `url`, or as a `file` whose ref starts with `url:`."""
    out = [x.get("ref") or "" for x in _links(raw) if x.get("kind") == "url"]
    out += [x["ref"].removeprefix("url:") for x in _links(raw) if x.get("kind") == "file" and (x.get("ref") or "").startswith("url:")]
    return list(dict.fromkeys(out))


def _named(repo: str, aliases: dict) -> str:
    return aliases.get(repo, repo)


def _pulls(raw, aliases) -> list[tuple[str, str]]:
    found = [_PULL.match(x.get("ref") or "") for x in _links(raw) if x.get("kind") == "pr"]
    return list(dict.fromkeys((_named(m[1], aliases), m[2]) for m in found if m))


def _issues(raw, aliases) -> set[str]:
    return {f"{_named(m[1], aliases)}#{m[2]}" for m in map(_ISSUE.match, _web(raw)) if m}


def _own(raws, of) -> dict[int, str]:
    """Item number -> the one thing it names that no other item of its bot names too."""
    named = {r["number"]: of(r) for r in raws}
    counts = Counter(x for found in named.values() for x in found)
    return {n: x for n, found in named.items() if len(found) == 1 for x in found if counts[x] == 1}


def _chat(raw) -> set[str]:
    c = part(raw, "chat").get("id")
    return {c} if isinstance(c, str) and 0 < len(c) <= history.CHAT_MAX and c.split() == [c] else set()


def _task_page(raw, board: str | None, aliases) -> str | None:
    """The key of the one task whose page on the board it links. One that links several pages or issues names no task."""
    if not board:
        return None
    base = board.rstrip("/")
    keys = {m[1] for a in _web(raw) if a.startswith(base) and (m := _TASK_PAGE.fullmatch(a[len(base):]))}
    return keys.pop() if len(keys) == 1 and len(_issues(raw, aliases)) <= 1 else None


# --- a planned wait ---

_EVENTS = (("ci_finished", "checks of {}"), ("review", "review of {}"), ("review_comment", "review of {}"), ("pr_merged", "merge of {}"),
           ("comment", "a comment on {}"))
_NOTE = re.compile(r"^\s*automation\s+'([^']{1,200})'", re.I)
_BLANK_LINES = re.compile(r"\n\s*\n")


def _due(a: dict) -> int | None:
    due = part(a, "once").get("by") or a.get("nextRunAt")
    return int(due) if isinstance(due, int | float) and not isinstance(due, bool) else None


def _event(a: dict) -> str | None:
    """What can wake it sooner than its time, as a short phrase: `checks of #459`."""
    ons = [o for o in a.get("on") or [] if isinstance(o, dict)]
    if not ons:
        return None

    def target(o) -> str:
        name = part(o, "names").get(o.get("subject")) or str(o.get("subject") or "")
        return f"#{name.rsplit('#', 1)[1]}" if "#" in name else name.rsplit(":", 1)[-1] or "it"
    for event, words in _EVENTS:
        if o := next((o for o in ons if o.get("source") == "github" and o.get("event") == event), None):
            return words.format(target(o))[:80]
    o = ons[0]
    return (f"a change to {target(o)}" if o.get("source") == "github" else f"a {o.get('source') or 'source'} {o.get('event') or 'event'}")[:80]


def wait(raw: dict, automations: dict, now: int) -> dict:
    """The next time it wakes by itself: the nearest due time of its active automations, else the newest past one, else nothing."""
    dues = []
    for x in _links(raw):
        a = automations.get(x.get("ref")) if x.get("kind") == "automation" and x.get("active") else None
        if a and a.get("enabled", True) is not False and (due := _due(a)) is not None:
            dues.append((due, a))
    future = sorted(((d, a) for d, a in dues if d > now * 1000), key=lambda x: x[0])
    if future:
        event = _event(future[0][1])
        return {"until": iso(future[0][0]), **({"event": event} if event else {})}
    return {"until": iso(max(d for d, _ in dues))} if dues else {}


def wait_words(note) -> str | None:
    """What it waits for, in its own words, whole: a note often starts with what is finished. At most 200 characters."""
    if not isinstance(note, str):
        return None
    m = _NOTE.match(note)
    s = plain_text(m[1] if m else _BLANK_LINES.sub("\n", note.strip()))
    s = s[:-1].rstrip() if s and s.endswith(".") else s
    return s[:199].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…" if s and len(s) > 200 else s


# --- signs of life ---

def seen_at(shown, now: int) -> tuple[int, int] | None:
    """(when a working agent was last seen, how exact that is, in seconds), from `worker-show`. Orca calls a terminal live that
    waits at its prompt, so `live` alone is no sign. None when it is not live, or does not say when."""
    live = shown.get("liveness") if isinstance(shown, dict) else None
    if not isinstance(live, str) or not (live == "live" or live.startswith("live (")):
        return None
    if str(shown.get("activity") or "").startswith("waiting on its background task") or shown.get("lastActivity") == "just now":
        return now, 60
    m = _AGO.fullmatch(str(shown.get("lastActivity") or ""))
    return (now - int(m[1]) * _UNIT[m[2]], _UNIT[m[2]]) if m else None


def idle(shown) -> bool:
    """It ended its turn and waits at its prompt."""
    return seen_at(shown, 0) is not None and shown.get("activity") == "idle"


def sign(new: tuple[int, int] | None, was: dict | None, *, resting: bool) -> dict | None:
    """{"sent", "seen"}: the sign of life to send, and the newest one seen. Each new one is a change of the record, so while an agent
    goes on working only one in LIFE_EVERY is sent. When it stops, its last one is."""
    if new is None:
        return was and {"sent": was["seen"], "seen": was["seen"]}  # gone: the last one it gave
    at, exact = new
    if was is None:
        return {"sent": at, "seen": at}
    sent = was["sent"]
    if at - sent < exact:
        return {"sent": sent, "seen": max(was["seen"], sent)}  # the same moment, read a little later
    goes_on = at - was["seen"] >= exact
    seen = at if goes_on else was["seen"]
    return {"sent": seen if resting or not goes_on or at - sent >= LIFE_EVERY else sent, "seen": seen}


# --- reading ---

def _check(raw) -> None:
    """The parts every listed item is read for before it is made a record: a bad one must not reach the others."""
    closed, links = raw.get("closedAt"), raw.get("links")
    if closed is not None and (isinstance(closed, bool) or not isinstance(closed, int | float)):
        raise Unreadable("its closing time cannot be read")
    if links is not None and not (isinstance(links, list) and all(isinstance(x, dict) and isinstance(x.get("ref"), str | None) for x in links)):
        raise Unreadable("its links cannot be read")


def _text(v, n: int) -> str | None:
    return (v.strip()[:n] or None) if isinstance(v, str) else None


class Reader:
    def __init__(self, orca, s: dict, memory: Memory, *, now: int, origin=None):
        self.orca, self.s, self.memory, self.now, self.origin = orca, s, memory, now, origin or git_origin
        self.out, self.shown, self.failed = Found(), {}, 0
        self._repos = self._automations = None

    def _fail(self, what: str, e: Exception) -> None:
        """One read went wrong. Many of them mean that Orca itself does."""
        self.out.skipped.setdefault(what, str(e) if isinstance(e, Failed | Unreadable) else "its data could not be read")
        self.failed += 1
        if self.failed > FAILED_MAX:
            raise SourceFailed(f"more than {FAILED_MAX} reads failed: {e}")

    def read(self) -> Found:
        found, broken = bots(self.s["bots"], self.s["prefixes"])
        out = self.out
        out.names = {b.prefix: b.name for b in found}
        for f in broken:
            out.skipped[f"bot {f}"] = "its bot.json cannot be read, or another bot has its name"
        if self.memory.before is None:
            self.memory.before = [b.prefix for b in found]
        listed, whole = {}, not broken and self._all_there(found)
        for b in found:
            try:
                listed[b] = self._list(b)
            except Failed as e:
                out.skipped[f"bot {b.prefix}"] = str(e)
                whole = False
        out.names |= {p: n for p, n in self.memory.names.items() if p not in out.names and not whole}
        if not listed:
            raise SourceFailed(f"no bot could be read: {next(iter(out.skipped.values()))}")
        out.complete = whole
        raws = {b: self._usable(b, rows) for b, rows in listed.items()}
        self._look_for_missing(listed, found)
        named = []  # (the record, the codes it names now, the codes named on it before)
        for b, mine in raws.items():
            issues, chats = _own(mine, lambda r: _issues(r, self.s["aliases"])), _own(mine, _chat)
            for r in mine:
                if r.get("closedAt") and self.now - r["closedAt"] / 1000 > self.s["closed_days"] * 86400:
                    continue
                try:
                    named.append(self._item(b, r, issues.get(r["number"]), chats.get(r["number"])))
                except SourceFailed:
                    raise
                except (Failed, Unreadable, *MALFORMED) as e:
                    self._lose(b, str(r["number"]), e if isinstance(e, Failed | Unreadable) else Unreadable("its data could not be read"), _runs(r))
        open_now = {c for _, codes, _, _ in named for c in codes}
        for record, codes, asked, n in named:
            self._asks(record, codes, [(c, chat) for c, chat in asked if c not in open_now])
            if n in out.earlier:
                out.earlier[n] = [{**record, "progress": lines} for lines in out.earlier[n]]
        self._keep_what_was_not_read(listed, found)
        return out

    def _all_there(self, found: list[Bot]) -> bool:
        """Whether no bot that was read before lost its folder while Orca still has it: nobody would read its items. Orca's list names
        bots of other computers too, so a name that was never seen here says nothing."""
        lost = {name for prefix, name in self.memory.names.items() if prefix not in {b.prefix for b in found}} - {b.name for b in found}
        if not lost:
            return True
        try:
            names = {b["name"] for b in self.orca.read("bot", "list", "--json")["bots"]}
        except (Failed, *MALFORMED) as e:
            self._fail("the list of bots", e if isinstance(e, Failed) else Unreadable("it has another form"))
            return False
        for n in sorted(lost & names):
            self.out.skipped[f"bot {n}"] = "Orca has this bot, but its folder cannot be read"
        return not lost & names

    def _page(self, b: Bot, cursor: str | None) -> tuple[list, str | None]:
        page = self.orca.read("bot", "item", "list", "--bot", b.name, "--all", "--json", "--limit", "100", *(("--cursor", cursor) if cursor else ()))
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise Failed("its list of items has another form")
        return page["items"], page.get("nextCursor")

    def _list(self, b: Bot) -> list:
        """Every item of the bot. The list has the newest change first, so an item that changes while the pages are read moves to a page
        that was read already. So the front is read again until it shows nothing new."""
        rows, cursor = [], None
        for n in range(50):
            page, cursor = self._page(b, cursor)
            rows += page
            if not cursor:
                break
        else:
            raise Failed("its list of items does not end")
        if n == 0:
            return rows
        known = {str(r.get("number")) for r in rows if isinstance(r, dict)}
        for _ in range(10):
            page, cursor = self._page(b, None)
            late = [r for r in page if isinstance(r, dict) and str(r.get("number")) not in known]
            while cursor and len(late) == len(page):  # a whole page of them
                page, cursor = self._page(b, cursor)
                late += [r for r in page if isinstance(r, dict) and str(r.get("number")) not in known]
            if not late:
                return rows
            rows += late
            known |= {str(r["number"]) for r in late}
        raise Failed("its items change faster than they can be read")

    def _look_for_missing(self, listed, found: list[Bot]) -> None:
        """An item that was there in the last run and is in no list now. The bots are read one after the other, so one that changed hands
        in between is in neither list. Only what Orca itself says it no longer has is closed."""
        out, here, asked = self.out, {b.id for b in found}, 0
        for prefix in [b.prefix for b in listed]:
            for n in [i for i in self.memory.records.get(prefix, ()) if "/" not in i and i not in out.items]:
                asked += 1
                if asked > MISSING_MAX:  # the next runs ask for the others
                    out.skipped["the lists of items"] = f"more than {MISSING_MAX} items are missing from them"
                try:
                    owner = asked <= MISSING_MAX and part(part(self.orca.read("bot", "item", "show", n, "--json"), "item"), "owner").get("botId")
                    if isinstance(owner, str) and owner not in here:
                        continue  # it went to a bot this computer does not have
                except Gone:
                    continue
                except (Failed, *MALFORMED):
                    pass
                mine = [i for i in self.memory.records[prefix] if i.partition("/")[0] == n]
                out.quiet |= set(mine)
                out.by_bot.setdefault(prefix, []).extend(mine)

    def _usable(self, b: Bot, rows: list) -> list[dict]:
        out = []
        for n, r in enumerate(rows, 1):
            number = r.get("number") if isinstance(r, dict) else None
            if not isinstance(number, int) or isinstance(number, bool):
                self.out.skipped[f"{b.prefix}: item {n} in the list"] = "it has no number"
                self.out.complete = False  # nobody can tell which one it is
                continue
            if str(number) in self.out.items:  # it changed hands while the lists were read: the first one counts
                continue
            self.out.items[str(number)], self.out.bots[str(number)] = r, b
            try:
                _check(r)
                out.append(r)
            except Unreadable as e:
                self._lose(b, str(number), e, ())
        return out

    def _lose(self, b: Bot, number: str, e: Exception, runs) -> None:
        """An item that cannot be read: it and its runs stay on the board as they are."""
        self.out.unread[number] = str(e)
        self.out.quiet |= {f"{number}/{d['ref']}" for d in runs} | {i for ids in self.memory.records.values() for i in ids if i.startswith(f"{number}/")}
        self.out.skipped[f"{b.prefix}#{number}"] = str(e)
        self.out.by_bot.setdefault(b.prefix, []).append(number)

    def _keep_what_was_not_read(self, listed, found) -> None:
        """Names the records of the bots that could not be read, as far as they are known, and carries over what is remembered of them."""
        out, m = self.out, self.memory
        sent = {r["id"] for r in out.records}
        read = {b.prefix for b in listed}
        for prefix, ids in m.records.items():
            if prefix not in read:
                lost = [i for i in ids if i not in sent and i.partition("/")[0] not in out.items]
                out.quiet |= set(lost)
                out.by_bot[prefix] = lost
        out.quiet -= sent | out.unread.keys()
        for n, state in m.items.items():  # also of items it did not reach: read on from there once they are back
            if n not in out.states and (n in out.unread or n in out.quiet or not out.complete):
                out.states[n] = state
        for i, was in m.life.items():
            if i not in out.life and (i in out.quiet or i.partition("/")[0] in out.unread or not out.complete):
                out.life[i] = was

    # --- single reads ---

    def _show(self, d: dict):
        """Orca's answer about one run, or None."""
        ref = d.get("latest") or d["ref"]
        if ref not in self.shown:
            self.shown[ref] = None
            try:
                self.shown[ref] = self.orca.read("orchestration", "worker-show", "--dispatch", ref, "--json")
            except Gone:
                if d.get("state") != "missing":
                    self.out.skipped.setdefault(f"worker {ref}", "Orca no longer has this worker")
                self.shown[ref] = {}
            except Failed as e:
                self._fail(f"worker {ref}", e)
        return self.shown[ref]

    def _repo_of(self, d: dict) -> str | None:
        """The repo a run works in. Raises Unreadable when that is not known now: a guess could move the item to another project."""
        ref, known = d.get("latest") or d["ref"], self.memory.repos
        if ref not in known:
            shown = self._show(d)
            if shown is None:
                raise Unreadable("the worker that says its project could not be read")
            if not shown:
                return None
            known[ref] = str(shown.get("workspace") or "").split("::", 1)[0] or None
        if known[ref] is None:
            return None
        if self._repos is None:
            try:
                self._repos = {r.get("id"): r for r in self.orca.read("repo", "list", "--json")["repos"]}
            except (Failed, *MALFORMED) as e:
                raise SourceFailed(str(e) if isinstance(e, Failed) else "Orca's list of repos has another form") from None
        r = self._repos.get(known[ref])
        return self._repo_name(r) if r else None

    def _repo_name(self, r: dict) -> str | None:
        key = str(part(r, "gitRemoteIdentity").get("canonicalKey") or "")
        up = part(r, "upstream")
        if key.startswith("github.com/"):
            return key.removeprefix("github.com/")
        return f"{up['owner']}/{up['repo']}" if up.get("owner") and up.get("repo") else self.origin(r["path"]) if r.get("path") else None

    def _project(self, raw) -> str | None:
        """Of its pull requests' repos, else of the GitHub pages it links, else of the repo most of its workers ran in."""
        repos, aliases = self.s["repos"], self.s["aliases"]
        for found in ([r for r, _ in _pulls(raw, aliases)], [_named(m[1], aliases) for m in map(_GITHUB.match, _web(raw)) if m]):
            if mapped := [repos[r] for r in found if r in repos]:
                return Counter(mapped).most_common(1)[0][0]
        votes, newest = Counter(), {}
        for d in sorted(_runs(raw), key=lambda d: d.get("startedAt") or 0):
            repo = self._repo_of(d)
            if (key := repos.get(_named(repo, aliases)) if repo else None):
                votes[key] += 1
                newest[key] = d.get("startedAt") or 0
        return max(votes, key=lambda k: (votes[k], newest[k])) if votes else None

    def _autos(self) -> dict | None:
        if self._automations is None:
            try:
                self._automations = {a["id"]: a for a in self.orca.read("automations", "list", "--json")["automations"] if isinstance(a, dict) and isinstance(a.get("id"), str)}
            except (Failed, *MALFORMED) as e:
                self._fail("the automations", e if isinstance(e, Failed) else Unreadable("they have another form"))
                self._automations = False
        return self._automations or (None if self._automations is False else {})

    # --- the records ---

    def _names(self, b: Bot, rest: str) -> dict:
        """The name people know it by, and those the board may still have from the time before the gateway."""
        others = [p for p in self.memory.before if p != b.prefix][:NAMES_MAX]
        return {"shown_as": f"{b.prefix}#{rest}", "addresses": [f"orca:{p}#{rest}" for p in (b.prefix, *others)]}

    def _item(self, b: Bot, r: dict, issue: str | None, chat: str | None):
        if r.get("status") not in STATE:
            raise Unreadable(f"unknown status: {r.get('status')}")
        n, s, runs = str(r["number"]), self.s, _runs(r)
        stamps = [t for t in (r.get("lastActivityAt"), r.get("updatedAt"), r.get("createdAt")) if t]
        if not stamps:
            raise Unreadable("it has no time")
        page = _task_page(r, s["board"], s["aliases"])
        project = route(self._project(r), s["rules"], [r.get("title"), r.get("description"), r.get("doneMeans"), *(d.get("title") for d in runs)])
        if project is None and page and page.rsplit("-", 1)[0] in s["repos"].values():
            project = page.rsplit("-", 1)[0]
        mine = [self._run(b, r, d, project) for d in runs] if project else []
        key = _KEY.match(str(r["title"]))
        title, named = (key[2], key[1]) if key else (str(r["title"]), None)
        state, waits = STATE[r["status"]]
        record = {"id": n, **self._names(b, n), "kind": "work", "title": title.strip()[:300] or f"Item {n}", "state": state, "source_state": r["status"],
                  "owner": f"agent:{b.prefix}", "own_task": True, "last_activity_at": iso(max(stamps))}
        if chat:
            record["addresses"].append(f"chat:{chat}")
        if waits:
            record["waits_on"] = {"source": "source:orca", "human": f"human:{s['human']}"}.get(waits, f"agent:{b.prefix}")
        if waits == "human":
            record["blocked_reason"] = "needs_input"
        task = named if named and "-E" not in named else page
        for k, v in (("project", project), ("epic", named if named and "-E" in named else None), ("task", task), ("text", _text(r.get("description"), 2000)),
                     ("done_when", _text(r.get("doneMeans"), 300)), ("next_step", self._next(r, runs, waits))):
            if v:
                record[k] = v
        links = []
        if project:
            links = [{"type": "requested_by", "to": "https://github.com/{}/issues/{}".format(*issue.rsplit("#", 1))}] if issue else []
            links += [{"type": "delivered_by", "to": f"https://github.com/{repo}/pull/{k}"} for repo, k in _pulls(r, s["aliases"])]
            links += [{"type": "worked_by", "to": f"run:{d['ref']}"} for d in runs]
        record["links"] = links[:LINKS_MAX]
        unread = []
        if waits == "source":
            autos = self._autos()
            if autos is None:
                unread.append("wait")
            else:
                record["wait"] = wait(r, autos, self.now)
        self._signs(record, runs, mine, unread)
        asked = self._history(b, r, record, unread)
        if unread:
            record["not_read"] = sorted(unread)
        # Only now: an item that could not be read to the end leaves nothing half done.
        gone = {d["ref"] for d in runs if d.get("state") == "missing"}
        self.out.quiet |= {f"{n}/{ref}" for ref in gone}
        sent = [w for w, d in zip(mine, runs) if d["ref"] not in gone]
        self.out.records += [record, *sent]
        self.out.by_bot.setdefault(b.prefix, []).extend([n, *(f"{n}/{d['ref']}" for d in runs)])
        question = " ".join(t for t in (part(r, "question").get("text"), r.get("description")) if isinstance(t, str))
        return record, list(dict.fromkeys(DCODE.findall(question)))[:history.CODES], asked, n

    def _next(self, r, runs, waits) -> str | None:
        if waits == "worker" and (at := next((d for d in runs if d.get("state") == "working"), None)):
            return _text(f"Worker running: {at.get('title') or ''}".strip(), 200)
        if waits == "source":
            return _text(wait_words(part(r, "wait").get("text")), 200)
        if waits == "human":
            q = part(r, "question")
            first = (q.get("decisions") or [None])[0]
            return _text((first.get("question") if isinstance(first, dict) else None) or q.get("gist") or q.get("text"), 200)
        return None

    def _asks(self, record, codes, before) -> None:
        """The questions with a code that it names now, and those its bot named earlier, each only for the chat it was named in."""
        record["links"] += [{"type": "asks", "to": f"code:{c}"} for c in codes]
        record["links"] += [{"type": "asks", "to": f"code:{c}", "in": f"chat:{chat}"} for c, chat in before[:history.CODES]
                            if isinstance(chat, str) and chat and chat.split() == [chat] and len(chat) <= history.CHAT_MAX]
        if not record["links"]:
            del record["links"]

    def _run(self, b: Bot, r: dict, d: dict, project: str) -> dict:
        n, ref = f"{r['number']}/{d['ref']}", d["ref"]
        state = RUN.get(d.get("state") or "completed", "done")
        names = self._names(b, n)
        stamps = [t for t in (d.get("settledAt"), d.get("startedAt"), r.get("createdAt")) if t]
        out = {"id": n, **names, "addresses": [*names["addresses"], f"run:{ref}"], "kind": "run", "title": _text(d.get("title"), 300) or ref, "state": state,
               "source_state": d.get("state") or "completed", "owner": f"agent:{b.prefix}", "project": project, "last_activity_at": iso(max(stamps))}
        if state == "in_progress":
            out["waits_on"] = f"agent:{b.prefix}"
        at, subject = d.get("settledAt") or d.get("startedAt"), part(d, "report").get("subject")
        if at and isinstance(subject, str) and (ln := history.line(f"report:{ref}", iso(at), b.prefix, "report", plain_line(subject))):
            out["progress"] = [ln]
        working = d.get("state") == "working"
        shown = self._show(d) if working else None
        life = sign(seen_at(shown, self.now), self.memory.life.get(n), resting=idle(shown)) if working else \
            {"sent": int(d["settledAt"]) // 1000, "seen": int(d["settledAt"]) // 1000} if d.get("settledAt") else sign(None, self.memory.life.get(n), resting=False)
        if life:
            self.out.life[n] = life
            note = cut(d["title"], 120) if working and isinstance(d.get("title"), str) else None
            out["sign_of_life"] = {"at": iso(life["sent"] * 1000), **({"note": note} if note else {}), **({"idle": True} if working and idle(shown) else {})}
        else:
            out["not_read"] = ["sign_of_life"]  # it never showed any here; what the board has of it stays
        return out

    def _signs(self, record, runs, mine, unread) -> None:
        """The item lives as its newest run does. It rests only when every working run of it does. Orca gives no end for some runs that were
        stopped: one that nobody saw alive may be the newest, so then what the board has stays."""
        signs = [w["sign_of_life"] for w in mine if "sign_of_life" in w]
        working = [w for w in mine if w["source_state"] == "working"]
        if signs and (working or len(signs) == len(mine)):
            top = max(signs, key=lambda x: x["at"])
            resting = bool(working) and all(w.get("sign_of_life", {}).get("idle") for w in working)
            record["sign_of_life"] = {k: v for k, v in top.items() if k != "idle"} | ({"idle": True} if resting else {})
        elif runs:
            unread.append("sign_of_life")

    def _history(self, b: Bot, r: dict, record: dict, unread: list) -> list:
        """Its comments, questions and answers. Read again only when something happened on it."""
        n = str(r["number"])
        state, fresh = self.memory.items.get(n), []
        if state is None or state["last_activity"] is None or state["last_activity"] != r.get("lastActivityAt"):
            try:
                state, fresh = history.read(self.orca, r["number"], last_activity=r.get("lastActivityAt"), by=str(part(r, "owner").get("name") or b.name),
                                            human=self.s["human"], state=state)
                self.out.fresh.add(n)
            except (Failed, *MALFORMED) as e:
                self._fail(f"{b.prefix}#{n} (its comments)", e if isinstance(e, Failed) else Unreadable("its data could not be read"))
        if state is None:
            unread += ["progress", "answers", "asked_here"]
            return []
        self.out.states[n] = state
        lines = history.newest_lines(state)
        if lines:
            record["progress"] = lines
        asked, said = history.questions_here(state, waiting=r.get("status") == "needs_you", now=self.now)
        if asked:
            record["asked_here"] = asked
        if answers := sorted([*state["answers"], *said], key=lambda a: a["at"])[-history.ANSWERS:]:
            record["answers"] = answers
        if more := history.earlier(fresh, lines):
            self.out.earlier[n] = more
        return state["asked"]


def git_origin(path: str) -> str | None:
    """`owner/repo` of a folder's GitHub remote."""
    try:
        r = subprocess.run(["git", "-C", path, "config", "--get", "remote.origin.url"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    m = _REMOTE.search(r.stdout.strip()) if r.returncode == 0 else None
    return m[1] if m else None
