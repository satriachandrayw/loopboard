"""Orca bot item connector (read-only; docs/design-lifecycle-connectors.md, Part 1).

Runs six Orca CLI reads only: `bot item list`, `repo list`, `orchestration worker-show`, `bot list` (the names of this
computer's bots, for the ids an item had under another one), with `send_progress` `bot item show`, and with `send_wait`
`automations list` (once per run). Each Orca item becomes one item that asks for its own task; each of its worker
dispatches becomes one more item that the Orca item claims, as are its PRs and the one GitHub issue it links
(`own_issues`). Free text read: title, description,
done-means, the wait text, the question's first prompt and its decision codes, worker titles. With
`send_progress` (docs/design-task-page-f.md, Part A) also the bot's own item comments and each worker report's
subject, each cut to one plain line (`plainline.plain_line`), and the decision codes in the bot's comments with
the chat that posted each, kept in the cache and sent as `asked_codes`, so the item names every decision its bot
asked on it, not only the open one (the Worker links such a code only to an ask born in that chat). With `send_chat`,
the id of an item's chat when no other item shares it (`own_chat`, LOOPBOARD-181). With `send_beat` (§ The heartbeat marker), each
working dispatch's `worker-show` liveness and last activity, read on every sync, give the worker and its item a
beat, with the dispatch title as its note, and `beat_idle` when the worker sits idle at its prompt; a settled
dispatch's beat is its settle time (no read, no note). With `send_wait` (GitHub issue #7, docs/design-waiting-label.md),
each Waiting item's next wake from its active automation links (an automation's due time and event triggers, never
its prompt) and its wait note cut to a short line. With `send_own_comments` too (GitHub issue #9), the owner's own
comments and answers, each one plain line (an answer as the answer he gave, with the codes it answers). Without it
the owner's comments are never read; report bodies, a worker's progress note, event data other than a comment's
text (and, for his answers, which question it answers and whether a bot comment is a question), attachments, close
notes and automation prompts never are.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import routing
from .contract import BEAT_NOTE_MAX, PROGRESS_MAX, Item, SourceError, cut, earlier_lines, newest_lines, progress_line, rounds, split_key_prefix
from .plainline import MAX as PLAIN_MAX, plain_line
from .runs import Skips

# Orca status -> (status_category, who it waits on). An item and its workers are always the bot's (`agent:<prefix>`): the
# program a worker runs in (the dispatch's `agent`) is no one the owner can talk to, so it is never sent (loopboard#103).
STATUS = {
    "planned": ("todo", "bot"),
    "in_progress": ("in_progress", "worker"),
    "waiting": ("in_progress", "source"),
    "needs_you": ("blocked", "human"),
    "done": ("done", None),
    "canceled": ("canceled", None),
}
WORKER = {"working": "in_progress", "completed": "done", "failed": "canceled", "stopped": "canceled"}
DCODE = re.compile(r"(?<![A-Za-z0-9_-])D-[0-9]{1,6}(?![A-Za-z0-9_-])")
GH_URL = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)(?:/|$)")
ISSUE_URL = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)/issues/([0-9]+)(?:[/?#].*)?$")
PR_REF = re.compile(r"^([\w.-]+/[\w.-]+)#([0-9]+)$")
REMOTE = re.compile(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")
_NAME = re.compile(r"[^A-Za-z0-9._-]+")
_ARG = r"[A-Za-z0-9][A-Za-z0-9._=+/-]{0,199}"
# A page cursor as Orca returns it: base64-ish text or `<ms>:<n>` (`1797250000000:42`). The colon is allowed here
# only; never whitespace or a shell character.
_CURSOR = r"[A-Za-z0-9][A-Za-z0-9._=+/:-]{0,199}"
# The only Orca commands this connector runs (argv after the binary), matched in full.
ALLOWED = (
    re.compile(rf"bot\x00item\x00list\x00--bot\x00{_ARG}\x00--all\x00--json\x00--limit\x00100(\x00--cursor\x00{_CURSOR})?"),
    re.compile(r"repo\x00list\x00--json"),
    re.compile(r"orchestration\x00worker-show\x00--dispatch\x00[A-Za-z0-9_-]{1,64}\x00--json"),
    re.compile(r"bot\x00item\x00show\x00[0-9]{1,9}(\x00--after\x00e[0-9]{1,15})?\x00--json"),
    re.compile(r"automations\x00list\x00--json"),
    re.compile(r"bot\x00list\x00--json"),
)
# The most `bot item show` pages (50 events each) one run reads of one item; the next run reads on from there.
MAX_SHOW_PAGES = 40
MAX_CLAIMS = 50
MAX_CODES = 20
MAX_FORMER = 50  # the Worker's `former_ids` limit
CHAT_MAX = 100  # the Worker's `own_chat` limit
MAX_PAGES = 50


def _record_id(raw, n: int, prefix: str) -> str:
    """How the report names an item, also one with no number."""
    number = raw.get("number") if isinstance(raw, dict) else None
    return f"{prefix}#{number}" if isinstance(number, int) else f"item {n} in the list"


def _check_item(raw) -> None:
    """The parts every listed item is read for before it is mapped: a bad one must not reach the other items."""
    if not isinstance(raw, dict) or not isinstance(raw.get("number"), int) or isinstance(raw["number"], bool):
        raise SourceError("it has no number")
    closed, links = raw.get("closedAt"), raw.get("links")
    if closed is not None and (isinstance(closed, bool) or not isinstance(closed, (int, float))):
        raise SourceError("its closing time cannot be read")
    if links is not None and not (isinstance(links, list) and all(
            isinstance(x, dict) and isinstance(x.get("ref"), str | None) for x in links)):
        raise SourceError("its links cannot be read")


def slug(s: str) -> str:
    return _NAME.sub("-", (s or "").strip()).strip("-").lower()[:64]


def _iso(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(v, n) -> str | None:
    v = (v or "").strip() if isinstance(v, str) else ""
    return v[:n] or None


def _dispatches(raw) -> list[dict]:
    return [link for link in raw.get("links") or [] if link.get("kind") == "dispatch"]


def _norm(repo: str, aliases: dict) -> str:
    return aliases.get(repo, repo)


def web_links(raw) -> list[str]:
    """The web addresses an item links. `orca bot item link <n> --ref url:<address>` is stored as a file link whose
    ref starts with `url:`; any other file link is a path, never an address."""
    out = []
    for link in raw.get("links") or []:
        kind, ref = link.get("kind"), link.get("ref") or ""
        if kind == "url":
            out.append(ref)
        elif kind == "file" and ref.startswith("url:"):
            out.append(ref.removeprefix("url:"))
    return list(dict.fromkeys(out))


def pr_claims(raw, *, aliases: dict) -> list[str]:
    out = []
    for link in raw.get("links") or []:
        m = PR_REF.match(link.get("ref") or "") if link.get("kind") == "pr" else None
        if m:
            out.append(f"github:{_norm(m.group(1), aliases)}#{m.group(2)}")
    return list(dict.fromkeys(out))


def issue_refs(raw, *, aliases: dict) -> set[str]:
    """The GitHub issues an item links, as `<owner/repo>#<n>`."""
    urls = [ISSUE_URL.match(ref) for ref in web_links(raw)]
    return {f"{_norm(m.group(1), aliases)}#{m.group(2)}" for m in urls if m}


def own_issues(raws, *, aliases: dict) -> dict:
    """Item number -> the one GitHub issue it links, when no other listed item links it too (loopboard#49): the item
    and the issue are one piece of work, so the item claims it. An item with several issues is an umbrella over them
    and claims none."""
    linked = {r.get("number"): issue_refs(r, aliases=aliases) for r in raws}
    counts = Counter(i for refs in linked.values() for i in refs)
    return {n: i for n, refs in linked.items() if len(refs) == 1 for i in refs if counts[i] == 1}


# What follows the key is the title's words, for people only (loopboard#120).
TASK_PAGE = re.compile(r"/(?:#/task|tasks)/([A-Z][A-Z0-9]{1,9}-[0-9]{1,6})(?:/.*)?")


def linked_task(raw, *, board: str | None, aliases: dict) -> str | None:
    """The key of the one Loopboard task whose page (under `board`, the configured url) the item links (loopboard#70),
    or None. An item that links several task pages or several issues is an umbrella: it names no task."""
    if not board:
        return None
    base = board.rstrip("/")
    keys = {m.group(1) for r in web_links(raw) if r.startswith(base) and (m := TASK_PAGE.fullmatch(r[len(base):]))}
    return keys.pop() if len(keys) == 1 and len(issue_refs(raw, aliases=aliases)) <= 1 else None


def project_for(raw, *, repos: dict, aliases: dict, worker_repo: Callable[[dict], str | None]):
    """(project key, how): the PRs' repos, else GitHub URL links, else the repo most workers ran in
    (a tie goes to the newest worker); (None, None) when none maps."""
    prs = [c.split(":", 1)[1].rsplit("#", 1)[0] for c in pr_claims(raw, aliases=aliases)]
    mapped = [repos[r] for r in prs if r in repos]
    if mapped:
        return Counter(mapped).most_common(1)[0][0], "pr"
    urls = [GH_URL.match(ref) for ref in web_links(raw)]
    mapped = [repos[_norm(m.group(1), aliases)] for m in urls if m and _norm(m.group(1), aliases) in repos]
    if mapped:
        return Counter(mapped).most_common(1)[0][0], "url"
    votes: Counter = Counter()
    newest: dict[str, int] = {}
    for d in sorted(_dispatches(raw), key=lambda d: d.get("startedAt") or 0):
        r = worker_repo(d)
        r = _norm(r, aliases) if r else None
        if r in repos:
            votes[repos[r]] += 1
            newest[repos[r]] = d.get("startedAt") or 0
    if votes:
        return max(votes, key=lambda k: (votes[k], newest[k])), "worker"
    return None, None


def decision_codes(raw) -> list[str] | None:
    q = raw.get("question") or {}
    text = " ".join(t for t in (q.get("text"), raw.get("description")) if isinstance(t, str))
    codes = list(dict.fromkeys(DCODE.findall(text)))[:MAX_CODES]
    return codes or None


def map_item(raw, *, prefix: str, human: str, project: str | None, worker_ids: list[str],
             aliases: dict | None = None, issue: str | None = None, page_task: str | None = None) -> Item:
    status = raw.get("status")
    if status not in STATUS:
        raise SourceError(f"unknown status: {status}")
    category, waits = STATUS[status]
    running = [d for d in _dispatches(raw) if d.get("state") == "working"]
    next_step = None
    if waits in ("bot", "worker"):
        waiting = f"agent:{prefix}"
        if waits == "worker" and running:
            next_step = f"Worker running: {running[0].get('title') or ''}".strip()
    elif waits == "source":
        waiting = "source:orca"
        next_step = (raw.get("wait") or {}).get("text")
    elif waits == "human":
        waiting = f"human:{human}"
        q = raw.get("question") or {}
        first = ((q.get("decisions") or [{}])[0] or {}).get("question")
        next_step = first or q.get("gist") or q.get("text")
    else:
        waiting = None
    stamps = [s for s in (raw.get("lastActivityAt"), raw.get("updatedAt"), raw.get("createdAt")) if s]
    if not stamps:
        raise SourceError(f"no timestamps on item {raw.get('number')}")
    epic_key, task_key, title = split_key_prefix(str(raw["title"]))
    task_key = task_key or page_task  # a [KEY-n] in the title still wins over the linked task page
    issues = [f"github-issues:{issue}"] if issue else []
    claims = (issues + pr_claims(raw, aliases=aliases or {}) + worker_ids)[:MAX_CLAIMS] if project else []
    return Item(
        source="orca", external_id=f"{prefix}#{raw['number']}", title=title.strip()[:300] or f"Item {raw['number']}",
        url=None, status_category=category, raw_status=status, owner=f"agent:{prefix}", waiting_on=waiting,
        blocked_reason="needs_input" if status == "needs_you" else None,
        next_step=_text(next_step, 200), project_key=project, epic_key=epic_key, task_key=task_key,
        last_activity_at=_iso(max(stamps)), own_task=True,
        task_description=_text(raw.get("description"), 2000), task_done_when=_text(raw.get("doneMeans"), 300),
        claims=claims or None, decision_codes=decision_codes(raw))


# --- the scheduled wait (send_wait; GitHub issue #7) ---

WHAT_MAX = 90
_PAREN = re.compile(r"\s*\([^()]*\)")
_AUTOMATION_NOTE = re.compile(r"^\s*automation\s+'([^']{1,200})'", re.I)
# An automation's event triggers, as the phrase after "wakes on", first match wins.
_EVENTS = (("ci_finished", "checks of {}"), ("review", "review of {}"), ("review_comment", "review of {}"),
           ("pr_merged", "merge of {}"), ("comment", "a comment on {}"))


def wait_what(note) -> str | None:
    """A Waiting item's note as the short line the label shows: parenthetical parts dropped, cut at the first `;`,
    `Automation 'X' runs …` read as X, then the plain-line rule, without a closing full stop, at most WHAT_MAX
    characters on a word."""
    if not isinstance(note, str):
        return None
    m = _AUTOMATION_NOTE.match(note)
    s = m.group(1) if m else _PAREN.sub("", note).split(";", 1)[0]
    s = plain_line(s)
    s = s[:-1].rstrip() if s and s.endswith(".") else s  # one clause, not a sentence: no full stop
    if s and len(s) > WHAT_MAX:
        s = s[:WHAT_MAX].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return s


def _due(a: dict) -> int | None:
    """An automation's next run in ms: a one-time wait's deadline, else a repeating one's next run."""
    once = a.get("once") if isinstance(a.get("once"), dict) else {}
    due = once.get("by") or a.get("nextRunAt")
    return int(due) if isinstance(due, (int, float)) and not isinstance(due, bool) else None


def event_phrase(a: dict) -> str | None:
    """What can wake the automation sooner than its time (`checks of #459`), from its event triggers."""
    ons = [o for o in a.get("on") or [] if isinstance(o, dict)]
    if not ons:
        return None

    def target(o):
        names = o.get("names") if isinstance(o.get("names"), dict) else {}
        name = names.get(o.get("subject")) or str(o.get("subject") or "")
        return f"#{name.rsplit('#', 1)[1]}" if "#" in name else (name.rsplit(":", 1)[-1] or "it")

    for event, words in _EVENTS:
        o = next((o for o in ons if o.get("source") == "github" and o.get("event") == event), None)
        if o:
            return words.format(target(o))[:80]
    o = ons[0]
    if o.get("source") == "github":
        return f"a change to {target(o)}"[:80]
    return f"a {o.get('source') or 'source'} {o.get('event') or 'event'}"[:80]


def item_wait(raw: dict, automations: dict, now: int) -> dict:
    """`{"until", "event"}` of a Waiting item: the nearest future due time among its active automation links (with
    that automation's event), else the newest past one (an automation that has not run yet, so the Worker can call
    it overdue), else nothing booked."""
    dues = []
    for link in raw.get("links") or []:
        a = automations.get(link.get("ref")) if link.get("kind") == "automation" and link.get("active") else None
        if a and a.get("enabled", True) is not False and (due := _due(a)) is not None:
            dues.append((due, a))
    future = sorted(((d, a) for d, a in dues if d > now * 1000), key=lambda x: x[0])
    if future:
        return {"until": _iso(future[0][0]), "event": event_phrase(future[0][1])}
    if dues:
        return {"until": _iso(max(d for d, _ in dues)), "event": None}
    return {"until": None, "event": None}


def report_line(d: dict, *, prefix: str) -> dict | None:
    """A settled worker's report subject as one plain line of its bot (the body is never read)."""
    report = d.get("report") if isinstance(d.get("report"), dict) else {}
    at = d.get("settledAt") or d.get("startedAt")
    if not at or not isinstance(report.get("subject"), str):
        return None
    return progress_line(f"report:{d['ref']}", _iso(at), prefix, "report", plain_line(report["subject"]))


# `worker-show`'s `lastActivity`: `just now`, `<n>m ago`, `<n>h ago`, `<n>d ago` (the Orca CLI's relative time).
_AGO = re.compile(r"([0-9]{1,6})([mhd]) ago")
_UNIT = {"m": 60, "h": 3600, "d": 86400}
_BACKGROUND = "waiting on its background task"


def dispatch_beat(res, now: int) -> int | None:
    """A working dispatch's beat (epoch seconds) from its concise `worker-show`: only a live worker beats. A worker
    waiting on its own background command is busy, so it beats now; otherwise its last activity (`just now`,
    `38m ago`) is the beat. Orca reports an idle terminal as live, so liveness alone is never a beat. None when the
    worker is not live or its last activity is missing or unreadable."""
    if not isinstance(res, dict):
        return None
    live = res.get("liveness")
    if not isinstance(live, str) or not (live == "live" or live.startswith("live (")):
        return None
    activity = res.get("activity")
    if isinstance(activity, str) and activity.startswith(_BACKGROUND):
        return now
    last = res.get("lastActivity")
    if last == "just now":
        return now
    m = _AGO.fullmatch(last) if isinstance(last, str) else None
    return now - int(m.group(1)) * _UNIT[m.group(2)] if m else None


def dispatch_idle(res) -> bool:
    """A live worker idle at its prompt (`activity: idle`, the Orca CLI's word for a finished turn): it waits for
    input from its coordinator or the owner, so the Worker reads it Not working, not Quiet (GitHub issue #26). Mid-step
    (`working`, `working, but ...`), waiting on its own background command, or not live: not idle."""
    if not isinstance(res, dict):
        return False
    live = res.get("liveness")
    return isinstance(live, str) and (live == "live" or live.startswith("live (")) and res.get("activity") == "idle"


def map_worker(d: dict, *, item: dict, prefix: str, project: str | None, progress: bool = False,
               beat: int | None = None, idle: bool = False) -> Item:
    state = d.get("state") or "completed"
    category = WORKER.get(state, "done")
    agent = f"agent:{prefix}"
    stamps = [s for s in (d.get("settledAt"), d.get("startedAt"), item.get("createdAt")) if s]
    line = report_line(d, prefix=prefix) if progress else None
    return Item(
        source="orca", external_id=f"{prefix}#{item['number']}/{d['ref']}",
        title=(_text(d.get("title"), 300) or d["ref"]), url=None, status_category=category, raw_status=state,
        owner=agent, waiting_on=agent if category == "in_progress" else None, blocked_reason=None,
        next_step=None, project_key=project, epic_key=None, last_activity_at=_iso(max(stamps)),
        progress=[line] if line else None,
        beat_at=_iso(beat * 1000) if beat is not None else None,
        beat_note=cut(d.get("title"), BEAT_NOTE_MAX) if beat is not None and state == "working" else None,
        beat_idle=True if idle and beat is not None and state == "working" else None)


def git_origin(path: str) -> str | None:
    """`owner/repo` of a local folder's GitHub origin remote (read-only), else None."""
    try:
        p = subprocess.run(["git", "-C", path, "config", "--get", "remote.origin.url"], capture_output=True,
                           text=True, timeout=10, env=_child_env())
    except (OSError, subprocess.SubprocessError):
        return None
    m = REMOTE.search(p.stdout.strip()) if p.returncode == 0 else None
    return m.group(1) if m else None


def repo_name(rec: dict, *, git_remote) -> str | None:
    """`owner/repo` of an Orca repo record: its recorded remote identity, its upstream, else the
    folder's origin remote."""
    key = ((rec.get("gitRemoteIdentity") or {}).get("canonicalKey") or "")
    if key.startswith("github.com/"):
        return key.split("github.com/", 1)[1]
    up = rec.get("upstream") or {}
    if up.get("owner") and up.get("repo"):
        return f"{up['owner']}/{up['repo']}"
    if git_remote and rec.get("path"):
        return git_remote(rec["path"])
    return None


# What reading a record with an unexpected shape raises.
MALFORMED = (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError)


class DispatchNotFound(SourceError):
    """Orca no longer has the asked worker dispatch (`dispatch_not_found`). Any other Orca error is a plain
    SourceError, so an Orca that is down never reads as "no workers"."""


class OrcaDown(SourceError):
    """A read the whole run needs failed, so the run fails; never one record's fault."""


def _error_code(d) -> str | None:
    err = d.get("error") if isinstance(d, dict) else None
    code = err.get("code") if isinstance(err, dict) else err
    return code if isinstance(code, str) else None


def _envelope(out: str):
    try:
        d = json.loads(out)
    except (TypeError, ValueError):
        raise SourceError("orca returned invalid JSON") from None
    if not isinstance(d, dict) or not d.get("ok"):
        code = _error_code(d)
        raise (DispatchNotFound if code == "dispatch_not_found" else SourceError)(f"orca error: {code or 'unknown'}")
    return d.get("result")


def _load_cache(path) -> dict:
    if not path:
        return {}
    try:
        d = json.loads(Path(path).read_text())
        return {k: v for k, v in d.items() if isinstance(k, str) and (v is None or isinstance(v, str))}
    except (OSError, ValueError, AttributeError):
        return {}


def _load_progress(path) -> dict:
    """The cache file's `progress` map: item number -> {last_activity, last_event, lines}."""
    if not path:
        return {}
    try:
        d = json.loads(Path(path).read_text()).get("progress")
    except (OSError, ValueError, AttributeError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def _load_marks(path, progress: dict) -> tuple[int, set | None, list]:
    """What else the cache file keeps: `since`, the ids of the items that have a task on the board (`on_task`; None: the
    board never said, an older Worker), and the prefixes of this computer's bots.

    `since` (ms) is the time from which every comment counts. An item that is read for the first time sends its comments
    after it, so a new bot, with no cache yet, sends all of them. A cache of the version before this one has no `since`:
    it starts at the newest activity that version has read, and what it lost before that is only brought back by
    `lines_since`."""
    try:
        d = json.loads(Path(path).read_text()) if path else {}
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    since, known = d.get("since"), d.get("on_task")
    if not isinstance(since, int) or isinstance(since, bool):
        since = max((v["last_activity"] for v in progress.values() if isinstance(v.get("last_activity"), int)), default=0)
    return (since, {k for k in known if isinstance(k, str)} if isinstance(known, list) else None,
            [b for b in d.get("bots") or () if isinstance(b, str)])


# An owner's answer names each question it answers: `<prompt> (D-12) → <his answer>`, one line per question.
_ANSWER_LINE = re.compile(r"^(?P<q>.*?[(\[]D-[0-9]{1,6}[)\]][^→]*?)\s*→\s*(?P<a>.*)$")
_BRACKETED = re.compile(r"[(\[](D-[0-9]{1,6})[)\]]")


def own_code(prompt: str) -> str | None:
    """A question's own code: the last one in brackets. One before it is an older question it cites (loopboard#108)."""
    return found[-1] if (found := _BRACKETED.findall(prompt)) else None


QUESTIONS_KEPT = 20  # the newest questions whose codes the cache keeps, for an answer read on a later sync


def _answer_groups(text, codes) -> tuple[list[list], str | None]:
    """An owner's answer split per question: `[[his words, code]]` (code None when unknown), and the tail naming the
    question's codes when the answer has no `→` lines (None otherwise)."""
    if not isinstance(text, str):
        return [], None
    answers: list[list] = []  # [words, code]
    for ln in (x.strip() for x in text.splitlines()):
        if not ln:
            continue
        m = _ANSWER_LINE.match(ln)
        if m:
            answers.append([m["a"].strip(), own_code(m["q"])])
        elif answers:
            answers[-1][0] += "\n" + ln  # more of his words for the same answer
        else:
            answers.append([ln, None])
    if len(answers) == 1 and answers[0][1] is None:
        names = list(dict.fromkeys(codes or ()))
        answers[0][1] = names[0] if len(names) == 1 else None
        return answers, f" ({', '.join(names)})" if names else ""
    return answers, None


ANSWER_TEXT_MAX = 2000  # the Worker's `decision_answers` text limit
ANSWERS_KEPT = 20  # the newest answers the cache keeps and sends (the Worker takes 20 per item)


def own_answers(events: list[dict], *, human: str, questions: dict) -> list[dict]:
    """The owner's answers in `events` to coded questions, one per question he answered (loopboard#58): `{code, text,
    at, by, ref}`, his words whole (cut only at ANSWER_TEXT_MAX), `at` in epoch seconds, `ref` as `own_lines` names
    the line. A part whose code is unknown (an answer to a question with several codes and no `→` lines) is left
    out: it cannot say which decision it answers."""
    out = []
    for e in events:
        actor = e.get("actor") if isinstance(e.get("actor"), dict) else {}
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("kind") != "commented" or actor.get("kind") != "owner" or not e.get("id") or not e.get("at"):
            continue
        if not data.get("answers"):
            continue
        groups, _ = _answer_groups(data.get("text"), questions.get(str(data["answers"])) or [])
        parts = [(w, c) for w, c in groups if w.strip()]
        for n, (words, code) in enumerate(parts):
            if not code:
                continue
            ref = f"answer:{e['id']}" if len(parts) == 1 else f"answer:{e['id']}:{code}"
            out.append({"code": code, "text": cut(words.strip(), ANSWER_TEXT_MAX), "at": int(e["at"]) // 1000,
                        "by": f"human:{human}", "ref": ref})
    return out


def kept_answers(new: list[dict], old) -> list[dict]:
    """This read's answers merged with the kept ones (by ref, a new read wins), oldest first, the newest
    ANSWERS_KEPT."""
    by_ref = {a["ref"]: a for a in [*(old or []), *new] if isinstance(a, dict) and a.get("ref")}
    return sorted(by_ref.values(), key=lambda a: (a["at"], a["ref"]))[-ANSWERS_KEPT:]


def answer_parts(text, codes) -> list[tuple[str, str | None]]:
    """An owner's answer as he gave it, one part per question it answers: the option he picked or his own words,
    not the `<prompt> (D-12) → ` wrapper, through the plain-line rule, then the code it answers in brackets, so the
    page can tell it from the decision row and the Worker can leave out the ones a decision row already shows.
    Each part is `(text, code)`; an answer with no `→` lines is one part naming `codes` (the question's), code None
    when it names several or none. Empty when nothing is left."""
    answers, tail = _answer_groups(text, codes)
    out = []
    for words, code in answers:
        body = plain_line(words)
        if not body:
            continue
        end = tail if tail is not None else (f" ({code})" if code else "")
        out.append((f"{cut(body, PLAIN_MAX - len(end))}{end}", code))
    return out


def _prompts(data: dict) -> list[tuple[str, list[str]]]:
    """The questions of a bot's ask as Orca stores them: `(prompt, its choices)`."""
    ask = data.get("ask") if isinstance(data.get("ask"), dict) else {}
    out = []
    for q in ask.get("questions") or ():
        if isinstance(q, dict) and isinstance(q.get("prompt"), str):
            labels = [o.get("label") for o in q.get("options") or () if isinstance(o, dict)]
            out.append((q["prompt"], [x.strip()[:300] for x in labels if isinstance(x, str) and x.strip()]))
    return out


UNCODED_KEPT = 10  # the Worker's `uncoded_asks` limit
UNCODED_SECONDS = 2 * 86400  # sent for this long after the question or its answer, then only while the item waits on it


def uncoded_asks(state: dict, events: list[dict], *, human: str) -> list[dict]:
    """The questions the bot asked without naming a code anywhere, newest last, each with his answer once he gave it: the kept
    ones and this read's (loopboard#108)."""
    out = {a["ref"]: dict(a) for a in state.get("uncoded") or ()}
    for e in events:
        actor = e.get("actor") if isinstance(e.get("actor"), dict) else {}
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("kind") != "commented" or not e.get("id") or not e.get("at"):
            continue
        text = data.get("text") if isinstance(data.get("text"), str) else ""
        if actor.get("kind") == "bot" and data.get("ask"):
            chat, asked = actor.get("chatId"), _prompts(data)
            if not isinstance(chat, str) or not 0 < len(chat) <= CHAT_MAX or DCODE.search(" ".join([text, *(p for p, _ in asked)])):
                continue
            for n, (prompt, options) in enumerate(asked):
                ref = str(e["id"]) if len(asked) == 1 else f"{e['id']}:{n}"
                out[ref] = {"ref": ref, "chat": chat, "at": int(e["at"]) // 1000, "options": options[:10], "prompt": prompt}
        elif actor.get("kind") == "owner" and data.get("answers"):
            mine = [a for a in out.values() if a["ref"].partition(":")[0] == str(data["answers"])]
            for a in mine:
                # Several at once: one line each, `<prompt> → <his answer>`.
                said = text if len(mine) == 1 else next(
                    (ln.partition(" → ")[2] for ln in text.splitlines() if ln.startswith(a["prompt"] + " → ")), "")
                if len(mine) == 1 and said.startswith(a["prompt"] + " → "):
                    said = said[len(a["prompt"]) + 3:]
                if said.strip() and "answer" not in a:
                    a["answer"] = {"text": cut(said.strip(), ANSWER_TEXT_MAX), "at": int(e["at"]) // 1000, "by": f"human:{human}",
                                   "ref": f"answer:{e['id']}" + (f":{a['ref'].partition(':')[2]}" if len(mine) > 1 else "")}
    return sorted(out.values(), key=lambda a: (a["at"], a["ref"]))[-UNCODED_KEPT:]


def uncoded_payload(kept: list[dict], *, waiting: bool, now: int) -> list[dict] | None:
    """`waiting`: the item waits on him, so its newest unanswered ask is the open one."""
    last = max((a["at"] for a in kept), default=None)
    out = []
    for a in kept:
        is_open = waiting and "answer" not in a and a["at"] == last
        if is_open or max(a["at"], (a.get("answer") or a)["at"]) >= now - UNCODED_SECONDS:
            out.append({**{k: v for k, v in a.items() if k != "prompt"}, **({"open": True} if is_open else {})})
    return out or None


def _questions(state: dict, events: list[dict]) -> dict:
    """The codes of the newest bot questions (`{event id: [codes]}`), the kept ones and this read's."""
    out = dict(state.get("questions") or {})
    for e in events:
        actor = e.get("actor") if isinstance(e.get("actor"), dict) else {}
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("kind") == "commented" and actor.get("kind") == "bot" and data.get("ask") and e.get("id"):
            own = [own_code(p) for p, _ in _prompts(data)]
            out[str(e["id"])] = list(dict.fromkeys(own if own and all(own) else DCODE.findall(data.get("text") or "")))
    newest = sorted(out, key=lambda k: int(k[1:]) if k[1:].isdigit() else 0)[-QUESTIONS_KEPT:]
    return {k: out[k] for k in newest}


def own_lines(events: list[dict], *, human: str, questions: dict) -> list[dict]:
    """The owner's comments and answers in `events`, each one plain line by `human:<owner>`. An answer (`answers`
    names the question's event) is one line per question it answers (`answer_parts`), under ref
    `answer:<event id>`, or `answer:<event id>:<code>` when it answers several."""
    out = []
    for e in events:
        actor = e.get("actor") if isinstance(e.get("actor"), dict) else {}
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("kind") != "commented" or actor.get("kind") != "owner" or not e.get("id") or not e.get("at"):
            continue
        if data.get("answers"):
            parts = answer_parts(data.get("text"), questions.get(str(data["answers"])) or [])
            for n, (text, code) in enumerate(parts):
                ref = f"answer:{e['id']}" if len(parts) == 1 else f"answer:{e['id']}:{code or n}"
                out.append(progress_line(ref, _iso(e["at"]), f"human:{human}", "comment", text))
        else:
            out.append(progress_line(str(e["id"]), _iso(e["at"]), f"human:{human}", "comment",
                                     plain_line(data.get("text"))))
    return out


def _seq(ln: dict) -> int:
    """The number of the event a line came from (`e12`, `answer:e12`, `answer:e12:D-3`)."""
    m = re.match(r"(?:answer:)?e([0-9]+)(?::|$)", ln["ref"])
    return int(m.group(1)) if m else 0


# The mark of a message he sent from the board, which the connector for the gateway put on the item (sources/orca/connector/commands.py).
_SENT_FROM_BOARD = re.compile(r"\[loopboard [A-Za-z0-9_-]{1,64}\]\s*$")


def _from_the_board(e: dict) -> bool:
    """The task shows such a message already, so after a way back from the gateway it is no comment of his as well."""
    data = e.get("data") if isinstance(e.get("data"), dict) else {}
    return isinstance(data.get("text"), str) and bool(_SENT_FROM_BOARD.search(data["text"]))


def item_lines(run_cli, *, cli: str, raw: dict, bot: str, state: dict | None, own: bool = False,
               human: str = "owner", answers: bool = False, uncoded: bool = False, since: int = 0) -> tuple[dict, list[dict]]:
    """The item's progress state after reading the events that came after `state`'s last event, and every line in them,
    oldest first: the bot's own comments, each cut to one plain line, merged in the state with the lines kept so far
    (newest 5). With `own`, also the owner's comments and answers (`own_lines`, newest 5 of their own) and the codes of
    the newest questions. Read from the first event, only comments after `since` (ms) become lines; the codes and
    answers come from all of them."""
    state = dict(state or {})
    cursor, events, all_read = state.get("last_event"), [], True
    # What comes after a cursor is new, whatever its time; `since` goes on only in a first read that is not finished yet.
    since = state.get("since", 0) if cursor else since
    for _ in range(MAX_SHOW_PAGES):
        res = _envelope(run_cli([cli, "bot", "item", "show", str(raw["number"]),
                                 *(["--after", cursor] if cursor else []), "--json"]))
        page = res.get("events") if isinstance(res, dict) else None
        if not isinstance(page, list):
            raise SourceError("unexpected item show shape")
        events += page
        nxt = res.get("nextCursor")
        if not nxt or nxt == cursor or not page:
            break
        cursor = nxt
    else:
        all_read = False
    last = events[-1]["id"] if events else state.get("last_event")
    events = [e for e in events if not _from_the_board(e)]
    by = ((raw.get("owner") or {}).get("name") if isinstance(raw.get("owner"), dict) else None) or bot
    new, codes = [], []
    for e in events:
        actor = e.get("actor") if isinstance(e.get("actor"), dict) else {}
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("kind") == "commented" and actor.get("kind") == "bot" and e.get("id") and e.get("at"):
            if e["at"] > since:
                new.append(progress_line(str(e["id"]), _iso(e["at"]), by, "comment", plain_line(data.get("text"))))
            if isinstance(data.get("text"), str):
                codes.append([[c, actor.get("chatId")] for c in DCODE.findall(data["text"])])
    # The decision codes the bot asked on this item, newest first, each with the chat that posted it: an ask leaves
    # the open question once it is answered, often before the decision reaches Loopboard, so the item keeps naming
    # it. A code posted again keeps its newest chat.
    pairs = [p for found in reversed(codes) for p in reversed(found)] + [list(p) for p in state.get("asked") or []]
    seen, asked = set(), []
    for code, chat in pairs:
        if code not in seen:
            seen.add(code)
            asked.append([code, chat])
    out = {"last_activity": raw.get("lastActivityAt") if all_read else None, "last_event": last,
           "lines": newest_lines([*reversed(new), *(state.get("lines") or [])]),
           "asked": asked[:MAX_CODES], **({} if all_read else {"since": since})}
    if own:
        qs = _questions(state, events)
        mine = own_lines([e for e in events if (e.get("at") or 0) > since], human=human, questions=qs)
        new += mine
        out.update(own=newest_lines([*reversed(mine), *(state.get("own") or [])]), questions=qs)
        if answers:  # his answers to coded questions, whole, for the Worker to answer their decisions (#58)
            out["answers"] = kept_answers(own_answers(events, human=human, questions=qs), state.get("answers"))
        if uncoded:
            out["uncoded"] = uncoded_asks(state, events, human=human)
    return out, sorted((ln for ln in new if ln), key=lambda ln: (ln["at"], _seq(ln)))


def item_progress(st: dict, own: bool) -> list[dict] | None:
    """The lines an item sends: its newest 5, and with `own` the owner's newest 5 beside them, newest first."""
    lines = list(st.get("lines") or [])
    if own:
        # Times are to the second; at a tie the later event (its id `e<n>`) comes first.
        lines = sorted(lines + list(st.get("own") or []), key=lambda ln: (ln["at"], _seq(ln)), reverse=True)
    return lines or None


def own_chats(raws) -> dict:
    """Item number -> its Orca chat id, for each item whose chat no other listed item shares (LOOPBOARD-181). An item
    made in a project's main chat shares it with every other item made there, so that chat names no single item."""
    def chat_of(r):
        c = (r.get("chat") or {}).get("id") if isinstance(r.get("chat"), dict) else None
        return c if isinstance(c, str) and c.strip() and len(c) <= CHAT_MAX else None
    counts = Counter(c for r in raws if (c := chat_of(r)))
    return {r.get("number"): c for r in raws if (c := chat_of(r)) and counts[c] == 1}


def asked_codes(asked, *, skip) -> list[dict] | None:
    """The `asked_codes` payload: the bot's earlier codes `[{code, chat}]`, newest first, at most MAX_CODES, without
    the codes in `skip` (named now by this item or by another item's open question or description)."""
    out = [{"code": c, "chat": chat} for c, chat in asked or () if c not in skip][:MAX_CODES]
    return out or None


@dataclass
class Read:
    """What one run read. The cache file keeps how far each item was read, and that moves on only in `save`, once the board
    has the comments: a run that is cut off, or whose request is refused, reads them again."""
    items: list[Item] = field(default_factory=list)
    # Rounds to send after `items`: the same items with their next lines, for one that has more than fit in a payload.
    later: list[list[Item]] = field(default_factory=list)
    cache: Path | None = None
    repos: dict = field(default_factory=dict)  # worker dispatch -> its Orca repo id
    before: dict = field(default_factory=dict)  # item number -> its progress state before this run
    after: dict = field(default_factory=dict)  # and after it
    since: tuple[int, int] = (0, 0)  # before and after
    on_task: set | None = None
    bots: list = field(default_factory=list)  # the prefixes of this computer's bots
    prefix: str = ""
    progress: bool = False

    def save(self, *, arrived: bool = True, refused=(), on_task: set | None = None) -> None:
        """Write the cache. `arrived`: the board took the run, except the items in `refused` (external ids). `on_task`:
        the items that have a task there, as it answered. None (an older Worker, or a run it refused) means that
        nothing it would have to know is sent on the next run."""
        if not self.cache:
            return
        state = {n: self.before.get(n) if f"{self.prefix}#{n}" in refused else st for n, st in self.after.items()} if arrived else self.before
        state = {n: st for n, st in state.items() if st}
        since = self.since[1 if arrived else 0]
        text = json.dumps({**self.repos, **({"progress": state} if state else {}), **({"since": since} if self.progress else {}),
                           **({"on_task": sorted(on_task)} if on_task is not None else {}),
                           **({"bots": self.bots} if self.bots else {})}, sort_keys=True)
        path = Path(self.cache)
        if text != "{}" and (not path.exists() or path.read_text(errors="replace") != text):
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(text)
            os.replace(tmp, path)


def collect(run_cli, *, cache=None, **options) -> list[Item]:
    """Every payload of a run, in the order it is sent, counted as arrived (`read` for one that is really sent)."""
    got = read(run_cli, cache=cache, **options)
    got.save(on_task=got.on_task)
    return got.items + [it for rows in got.later for it in rows]


def read(run_cli: Callable[[list[str]], str], *, cli: str, bot: str, prefix: str, human: str, repos: dict,
         aliases: dict, cache=None, closed_days: int = 30, now: int, git_remote=git_origin,
         route: routing.Route = routing.identity, progress: bool = False, beat: bool = False,
         wait: bool = False, own: bool = False, answers: bool = False, chat: bool = False, uncoded: bool = False,
         board: str | None = None, skips: Skips | None = None, lines_since: int | None = None,
         ask_board: Callable[[], set | None] | None = None) -> Read:
    """Workers first, then Orca items (a claim is filed once both are stored).

    With `progress`, an item is read again with `bot item show` only when its `lastActivityAt` moved since the last read
    (kept in the cache file's `progress` map), whether it is open or closed. Only an item that has a project, or one the
    board said is on a task (a person filed it, GitHub issue #89): the comments of any other stay unread until then. Each
    sends every comment it got since, in as many payloads as that takes (`Read.later`), and its newest 5 lines on every
    sync; ingest stores a line once. `lines_since` (ms) reads each of them once more from its first event and sends what
    was written after that time: the way to bring back lost comments, never part of a normal run.

    Each record also names the ids it would have under the other bots of this computer (`former_ids`, GitHub issue #90):
    item numbers are shared by all of them, so an item that changed bot is still the same record. An older Worker refuses
    that field, so it goes only to a board that says what is on a task: `ask_board` asks when the cache does not hold it.

    With `beat`, each working dispatch (its newest follow-up) is read with `worker-show` on every sync, since its
    liveness is live state; a settled one is never read for it. One read per dispatch per run serves both its repo
    and its beat.

    With `wait`, `automations list` is read once, and only when an item is Waiting; each Waiting item (one with no
    project too: filed by hand, it has a task) sends its next wake (`item_wait`) and its wait note cut short (`wait_what`) as its next step.

    With `own` (and `progress`; GitHub issue #9), the owner's comments and answers ride beside the bot's lines
    (`own_lines`, newest 5 of their own). A cache kept without them reads each item's history again once.

    With `answers` too (loopboard#58), his answers to the bot's coded questions ride as `decision_answers` (the newest
    20, whole), so the Worker answers those decisions on the board. A cache kept without them reads the history
    again once.

    With `chat` (LOOPBOARD-181), each item whose Orca chat no other item of the bot shares sends it as `own_chat`
    (`own_chats`), so the Worker links a decision asked in that chat to the item's task. A chat several items
    share (a project's main chat) names no single card and is never sent.

    `skips` (runs.Skips) notes what could not be read, and the rest is returned: an item (it and its workers are left
    out), or one worker's or one item's own read (the record goes without what that read adds). After such a failed read
    Orca is asked for its repos once more: when that fails too, Orca is down and the run fails."""
    skips = Skips() if skips is None else skips
    raws, cursor = [], None
    for _ in range(MAX_PAGES):
        page = _envelope(run_cli([cli, "bot", "item", "list", "--bot", bot, "--all", "--json", "--limit", "100",
                                  *(["--cursor", cursor] if cursor else [])]))
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise SourceError("unexpected item list shape")
        raws += page["items"]
        cursor = page.get("nextCursor")
        if not cursor:
            break
    else:
        raise SourceError("too many item pages")
    listed, raws = raws, []
    for n, r in enumerate(listed, 1):
        try:
            _check_item(r)
            raws.append(r)
        except SourceError as e:
            skips.add(_record_id(r, n, prefix), e)
    mine = own_chats(raws) if chat else {}  # over every listed item, closed long ago or not
    issues = own_issues(raws, aliases=aliases)  # over every listed item too
    if closed_days:
        raws = [r for r in raws if not r.get("closedAt") or now - r["closedAt"] / 1000 <= closed_days * 86400]
    seen: dict = _load_cache(cache)
    prog: dict = _load_progress(cache)
    since, on_task, bots = _load_marks(cache, prog)
    if on_task is None and raws and ask_board:
        on_task = ask_board()
    out = Read(cache=cache, repos=seen, before=prog, since=(since, since if lines_since is None else min(since, lines_since)),
               on_task=on_task, bots=bots, prefix=prefix, progress=progress)
    kept: dict = out.after
    more: dict[str, list] = {}  # item external id -> the payloads of lines that go before its newest ones
    records = None
    shown: dict = {}  # this run's worker-show answers, by dispatch

    autos = None

    def automations() -> dict:
        nonlocal autos
        if autos is None:
            try:
                res = _envelope(run_cli([cli, "automations", "list", "--json"]))
            except SourceError as e:
                raise OrcaDown(str(e)) from None
            listed = res.get("automations") if isinstance(res, dict) else None
            if not isinstance(listed, list):
                raise OrcaDown("unexpected automations shape")
            autos = {a["id"]: a for a in listed if isinstance(a, dict) and isinstance(a.get("id"), str)}
        return autos

    def repo_records() -> dict:
        try:
            listed = _envelope(run_cli([cli, "repo", "list", "--json"]))
            return {r.get("id"): r for r in (listed or {}).get("repos") or []}
        except (SourceError, *MALFORMED) as e:
            raise OrcaDown(str(e) if isinstance(e, SourceError) else "unexpected repo list shape") from None

    def read_failed(what: str, e: Exception) -> None:
        """One read failed: the record's own fault when Orca still answers, else the run's."""
        nonlocal records
        records = repo_records()
        try:
            skips.failed_read(what, e)
        except (SourceError, *MALFORMED):
            raise OrcaDown(str(e)) from None

    def worker_show(d: dict):
        """The dispatch's worker-show, or None when Orca no longer has it or cannot read it (`read_failed`). One the
        item list already calls missing is no fault: Orca dropped it on purpose."""
        ref = d.get("latest") or d.get("ref")
        if ref not in shown:
            shown[ref] = None
            try:
                shown[ref] = _envelope(run_cli([cli, "orchestration", "worker-show", "--dispatch", ref, "--json"]))
            except DispatchNotFound:
                if d.get("state") != "missing":
                    skips.add(f"worker {ref}", "Orca no longer has this worker")
            except SourceError as e:
                read_failed(f"worker {ref}", e)
        return shown[ref]

    def worker_beat(d: dict) -> int | None:
        """A working dispatch's beat from its worker-show; a settled one's is its settle time (no read)."""
        if not beat:
            return None
        if d.get("state") != "working":
            return int(d["settledAt"]) // 1000 if d.get("settledAt") else None
        ref = d.get("latest") or d.get("ref")
        return dispatch_beat(worker_show(d), now) if ref else None

    def worker_idle(d: dict) -> bool:
        """A working dispatch idle at its prompt, from the same worker-show (#26)."""
        ref = d.get("latest") or d.get("ref")
        return bool(beat and d.get("state") == "working" and ref and dispatch_idle(worker_show(d)))

    def worker_repo(d: dict) -> str | None:
        nonlocal records
        ref = d.get("latest") or d.get("ref")
        if not ref:
            return None
        if ref not in seen:
            res = worker_show(d)
            if res is None:
                return None  # gone: no vote, and not cached as "no repo", which could move the item for good
            ws = (res or {}).get("workspace") or "" if isinstance(res, dict) else ""
            seen[ref] = ws.split("::", 1)[0] or None
        if seen[ref] is None:
            return None
        if records is None:
            records = repo_records()
        rec = records.get(seen[ref])
        return repo_name(rec, git_remote=git_remote) if rec else None

    def other_bots() -> list[str]:
        """The prefixes of the other bots of this computer; when they cannot be read, the ones known from before."""
        try:
            res = _envelope(run_cli([cli, "bot", "list", "--json"]))
            out.bots = sorted({slug(b["name"]) for b in res["bots"]} - {""})
        except (SourceError, *MALFORMED) as e:
            read_failed("the list of bots", e)
        return [n for n in out.bots if n != prefix][:MAX_FORMER]

    others = other_bots() if on_task is not None and raws else []

    workers, items = [], []
    asked: dict[str, list] = {}  # item external id -> [code, chat] its bot asked (history, newest first)
    def read_item(r: dict) -> None:
        if r.get("status") not in STATUS:
            raise SourceError(f"unknown status: {r.get('status')}")
        project, _ = project_for(r, repos=repos, aliases=aliases, worker_repo=worker_repo)
        page_task = linked_task(r, board=board, aliases=aliases)
        # Routing rules read the item's own words and its workers' titles; its workers go with it.
        project = route(project, texts=[r.get("title"), r.get("description"), r.get("doneMeans"),
                                        *(d.get("title") for d in _dispatches(r))])
        # An item with only a task page takes the task's project, when the repo map knows it (an unknown project
        # key would get the whole request refused).
        if project is None and page_task and (k := page_task.rsplit("-", 1)[0]) in repos.values():
            project = k
        ws = [map_worker(d, item=r, prefix=prefix, project=project, progress=progress, beat=worker_beat(d),
                         idle=worker_idle(d))
              for d in _dispatches(r)] if project else []
        # The item still claims a worker Orca dropped, but its record is not sent: the list has only its id left,
        # which would overwrite the title, agent and state the board already holds.
        gone = {f"{prefix}#{r['number']}/{d['ref']}" for d in _dispatches(r) if d.get("state") == "missing"}
        mine_ws = [w for w in ws if w.external_id not in gone]
        it = map_item(r, prefix=prefix, human=human, project=project,
                      worker_ids=[f"orca:{w.external_id}" for w in ws], aliases=aliases,
                      issue=issues.get(r.get("number")), page_task=page_task)
        it.own_chat = mine.get(r.get("number"))
        # Every Waiting item, with or without a project: one filed by hand has a task all the same.
        if wait and r.get("status") == "waiting":
            it.wait = item_wait(r, automations(), now)
            it.next_step = _text(wait_what((r.get("wait") or {}).get("text")), 200)
        # The item beats with its newest dispatch (a working one's note rides along). It is idle at its prompt
        # only when every working dispatch is (#26).
        beating = [w for w in ws if w.beat_at]
        if beating:
            top = max(beating, key=lambda w: w.beat_at)
            it.beat_at, it.beat_note = top.beat_at, top.beat_note
            running = [w for w in ws if w.raw_status == "working"]
            it.beat_idle = True if running and all(w.beat_idle for w in running) else None
        num = str(r["number"])
        st = prog.get(num)
        if st is not None:
            kept[num] = st  # also of one that has no project now: it is read on from there once it has
        if others:
            for x in [it, *ws]:
                x.former_ids = [other + x.external_id.removeprefix(prefix) for other in others]
        if progress and (project or it.external_id in (on_task or ())):
            if lines_since is not None:
                st = None
            if st is not None and ("asked" not in st or (own and "own" not in st)
                                   or (own and answers and "answers" not in st) or (uncoded and "uncoded" not in st)):
                # Read before asked codes (or the owner's lines) were kept: read the whole history again once
                # (lines dedupe).
                st = {k: v for k, v in st.items() if k != "last_event"}
                st["last_activity"] = None
            fresh: list[dict] = []
            start = out.since[1]
            # One never read whose last activity is before `since` has nothing to send.
            if st is not None and st.get("last_activity") != r.get("lastActivityAt") or st is None and (r.get("lastActivityAt") or 0) > start:
                try:
                    st, fresh = item_lines(run_cli, cli=cli, raw=r, bot=bot, state=st, own=own, human=human,
                                           answers=own and answers, uncoded=own and uncoded, since=start)
                    kept[num] = st
                except (SourceError, *MALFORMED) as e:  # its comments wait for the next run; the item still goes
                    read_failed(f"{prefix}#{num} (its comments)", e)
                    st = prog.get(num)
            st = st or {}
            it.progress = item_progress(st, own)
            more[it.external_id] = earlier_lines(fresh, it.progress, PROGRESS_MAX * (2 if own else 1))
            if own and answers and st.get("answers"):
                it.decision_answers = [dict(a) for a in st["answers"]]
            if uncoded and own:
                it.uncoded_asks = uncoded_payload(st.get("uncoded") or [], waiting=r.get("status") == "needs_you", now=now)
            asked[it.external_id] = st.get("asked") or []
        # Only now: an item that could not be read to the end leaves nothing half done.
        workers.extend(mine_ws)
        items.append(it)
    for r in raws:
        try:
            read_item(r)
        except OrcaDown:
            raise
        except (SourceError, *MALFORMED) as e:
            skips.add(f"{prefix}#{r['number']}", e)
            if (old := prog.get(str(r["number"]))) is not None:
                kept[str(r["number"])] = old  # what was read of it before stays for the next run
    skips.require(len(items))
    # A code an item's open question or description names now goes with that item only, never from another
    # item's history: the item being answered on gets the decision.
    open_now = {c for it in items if it.project_key or it.external_id in asked for c in it.decision_codes or ()}
    for it in items:
        if it.external_id in asked:
            it.asked_codes = asked_codes(asked[it.external_id], skip=open_now)
    # Oldest lines first: an item with more than one payload of them goes out with the first, and again in later rounds.
    out.items, out.later = rounds(workers + items, more)
    if not progress:
        out.after = prog  # a map kept earlier is left as it was
    return out


def check_argv(args: list[str]) -> None:
    joined = "\x00".join(args)
    if not any(p.fullmatch(joined) for p in ALLOWED):
        raise SourceError("refused orca command")


def _child_env(exclude=()) -> dict[str, str]:
    """Minimal environment for a child process: never a Loopboard or GitHub token."""
    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG") and k not in exclude}


def run_cli_subprocess(argv: list[str], *, exclude=()) -> str:
    check_argv(argv[1:])
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=_child_env(exclude))
    except (OSError, subprocess.SubprocessError):
        raise SourceError("cannot run orca") from None
    if p.returncode != 0:
        try:
            code = _error_code(json.loads(p.stdout))
        except (TypeError, ValueError):
            code = None
        raise (DispatchNotFound if code == "dispatch_not_found" else SourceError)(f"orca exited {p.returncode}")
    return p.stdout


def replay_runner(directory) -> Callable[[list[str]], str]:
    """Answers from recorded files: list-1.json (then list-<cursor>.json), repos.json, bots.json, worker-<dispatch>.json and
    show-<n>.json (show-<n>-after-<event>.json for `--after`)."""
    d = Path(directory)

    def run(argv: list[str]) -> str:
        args = argv[1:]
        check_argv(args)
        if args[:3] == ["bot", "item", "list"]:
            name = f"list-{args[-1]}.json" if "--cursor" in args else "list-1.json"
        elif args[:2] == ["repo", "list"]:
            name = "repos.json"
        elif args[:2] == ["bot", "list"]:
            name = "bots.json"
        elif args[:3] == ["bot", "item", "show"]:
            name = f"show-{args[3]}-after-{args[5]}.json" if "--after" in args else f"show-{args[3]}.json"
        else:
            name = f"worker-{args[3]}.json"
        try:
            return (d / name).read_text()
        except OSError:
            raise SourceError(f"missing replay file {name}") from None

    return run
