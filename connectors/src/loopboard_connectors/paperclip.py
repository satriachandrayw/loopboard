"""Paperclip issues and pending Board approvals, source `paperclip` (docs/design-lifecycle-connectors.md,
Part 4).

Read-only, through a few side-effect-free GET routes and nothing else: `check_route` holds the
full-match allowlist and every request passes it first, in `collect` and again in the HTTP getter.
The issue list and issue detail routes can run recovery revalidation (a write), so they are never
called; titles, identifiers, statuses and assignees come from the activity feed instead, and with
`send_body` an issue's description from the chat bootstrap route, which only reads.

The feed has no "since", so a state file keeps, per company, the newest row seen, and, per issue,
what the feed said about it. A run reads one page (newest first), applies the rows it has not seen
(oldest first), and flags a gap when the page was full and its oldest row is still newer than the
last one seen.
"""
from __future__ import annotations

import copy
import http.client
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import paperclip_cards
from .client import USER_AGENT
from .contract import ConfigError, Item, SourceError, clean_body
from .runs import Skips

SOURCE = "paperclip"
LIMIT = 500  # rows per activity page, the server's maximum
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
REFUSED = "refused paperclip route"
TEXT_IDS = 10  # issues per chat bootstrap request, the server's maximum

# path pattern -> (allowed query values: a set, or a pattern the whole value must match; required query keys)
ROUTES: tuple[tuple[re.Pattern, dict[str, set[str] | re.Pattern], set[str]], ...] = (
    (re.compile(rf"/api/companies/{UUID}/activity"), {"limit": {str(LIMIT)}, "entityType": {"issue"}}, {"limit"}),
    (re.compile(rf"/api/companies/{UUID}/approvals"), {"status": {"pending"}}, {"status"}),
    (re.compile(rf"/api/companies/{UUID}/agents"), {}, set()),
    (re.compile(rf"/api/issues/{UUID}/activity"), {}, set()),
    # Only with [paperclip.projects]: the issue each open workspace was made for. Always one project and
    # status=active: a project's full list holds every archived workspace too (thousands of rows, MBs).
    (re.compile(rf"/api/companies/{UUID}/execution-workspaces"), {"projectId": re.compile(UUID), "status": {"active"}},
     {"projectId", "status"}),
    # Only with `send_body`, `project_only` or `questions`: the one route that carries an issue's description, project,
    # assigned person and question cards and only reads. It says so in the server's source and skips the two writes the other issue reads make (recovery
    # revalidation, the run backfill). Its comments, runs and activity are never read here.
    (re.compile(rf"/api/companies/{UUID}/issues/chat-bootstrap"),
     {"ids": re.compile(rf"{UUID}(?:,{UUID}){{0,{TEXT_IDS - 1}}}")}, {"ids"}),
)

CATEGORY = {"backlog": "backlog", "todo": "todo", "in_progress": "in_progress", "in_review": "review",
            "done": "done", "blocked": "blocked", "cancelled": "canceled"}
CLOSED = ("done", "cancelled")
ANSWER_HOW = "Approve or reject it on the Paperclip board."
REF = re.compile(r"[A-Z][A-Z0-9]{1,9}-[0-9]+")
BACKFILL_MAX = 100  # issue-activity reads per run; the rest wait in the state for the next run
TEXT_MAX = 100  # issue descriptions read per run, open issues first; the rest wait for the next run
CARD_ISSUES_MAX = 300  # open issues whose question cards are read per run, the ones that moved last first
CARD_FAILS_MAX = 2  # requests for cards that may fail before the run stops asking for more
FETCH_ATTEMPTS = 3

# What reading a record with an unexpected shape raises.
MALFORMED = (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError)

Getter = Callable[[str, dict], Any]


def check_route(method: str, path: str, query: dict) -> None:
    """Refuse anything but a GET of an allowlisted path with allowlisted query values."""
    if method != "GET" or not isinstance(path, str) or not isinstance(query, dict):
        raise SourceError(REFUSED)
    for pattern, allowed, required in ROUTES:
        if pattern.fullmatch(path):
            if not required <= query.keys():
                raise SourceError(REFUSED)
            for k, v in query.items():
                rule = allowed.get(k)
                if rule is None or not isinstance(v, str):
                    raise SourceError(REFUSED)
                if not (rule.fullmatch(v) if isinstance(rule, re.Pattern) else v in rule):
                    raise SourceError(REFUSED)
            return
    raise SourceError(REFUSED)


def guarded(get: Getter) -> Getter:
    def g(path: str, query: dict) -> Any:
        check_route("GET", path, query)
        return get(path, query)
    return g


# --- HTTP ---

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # a redirect surfaces as an HTTPError and is refused; the key is never forwarded


def check_base_url(url) -> None:
    """https only; plain http is allowed solely for localhost / 127.0.0.1 (tests, a local server)."""
    try:
        u = urllib.parse.urlsplit(url)
        host = u.hostname
    except (ValueError, AttributeError):
        raise ConfigError("[paperclip] url is invalid") from None
    if u.scheme == "https" and host:
        return
    if u.scheme == "http" and host in ("localhost", "127.0.0.1"):
        return
    raise ConfigError("[paperclip] url must be https (http only for localhost or 127.0.0.1)")


def http_getter(base_url: str, key: str, *, sleep: Callable[[float], None] = time.sleep, opener=None) -> Getter:
    check_base_url(base_url)
    base = base_url.rstrip("/")
    opener = opener or urllib.request.build_opener(_NoRedirect)

    def scrub(msg: str) -> str:
        return msg.replace(key, "***") if key else msg

    def once(path: str, query: dict) -> Any:
        url = base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        req = urllib.request.Request(url, method="GET", headers={
            "Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": USER_AGENT})
        try:
            with opener.open(req, timeout=30) as resp:
                if resp.status != 200:
                    raise _HTTPStatus(resp.status)
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise _HTTPStatus(e.code) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException):
            raise _Transient() from None
        except ValueError:
            raise SourceError("Paperclip returned invalid JSON") from None

    def get(path: str, query: dict) -> Any:
        check_route("GET", path, query)
        for attempt in range(1, FETCH_ATTEMPTS + 1):
            try:
                return once(path, query)
            except _Transient:
                if attempt == FETCH_ATTEMPTS:
                    raise PaperclipUnreachable("Paperclip request failed") from None
            except _HTTPStatus as e:
                if 300 <= e.status < 400:
                    raise SourceError(f"Paperclip answered with a redirect (HTTP {e.status}); refused") from None
                if e.status < 500 or attempt == FETCH_ATTEMPTS:
                    raise PaperclipHTTPError(e.status) from None
            sleep(2 ** (attempt - 1))
    return get


class _Transient(Exception):
    pass


class PaperclipUnreachable(SourceError):
    """No answer after every attempt."""


class PaperclipHTTPError(SourceError):
    def __init__(self, status: int):
        super().__init__(f"Paperclip request failed (HTTP {status})")
        self.status = status


class _HTTPStatus(Exception):
    def __init__(self, status: int):
        super().__init__(status)
        self.status = status


def replay_getter(directory) -> Getter:
    """Answers from recorded files: activity.json, approvals.json, agents.json, chat-bootstrap.json (one company)
    and issue-<uuid>.json (that issue's activity). Routes are still checked."""
    d = Path(directory)

    def get(path: str, query: dict) -> Any:
        check_route("GET", path, query)
        parts = path.strip("/").split("/")
        name = f"issue-{parts[2]}.json" if parts[1] == "issues" else f"{parts[-1]}.json"
        try:
            return json.loads((d / name).read_text())
        except OSError:
            raise SourceError(f"replay file missing: {name}") from None
        except ValueError:
            raise SourceError(f"replay file is not JSON: {name}") from None
    return get


# --- state ---

def load_state(path) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        raise SourceError("Paperclip state file is unreadable") from None
    if not isinstance(data, dict):
        raise SourceError("Paperclip state file is unreadable")
    return data


def save_state(path, state: dict) -> None:
    """Write atomically with mode 600."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".paperclip-state-", dir=p.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, sort_keys=True)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --- collect ---

def _epoch(ts) -> float:
    if not isinstance(ts, str):
        raise SourceError("unexpected Paperclip response: a row without createdAt")
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        raise SourceError("unexpected Paperclip response: a bad createdAt") from None


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _name(s: str) -> str:
    return (re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "agent")[:64]


def _list(data, what: str, skips: Skips) -> list[dict]:
    """The rows of a listing; one that is no object is skipped."""
    if not isinstance(data, list):
        raise SourceError(f"unexpected Paperclip response ({what})")
    for n, r in enumerate(data, 1):
        if not isinstance(r, dict):
            skips.add(f"row {n} of {what}", "its data could not be read")
    return [r for r in data if isinstance(r, dict)]


def _dated(rows: list[dict], what: str, skips: Skips) -> list[dict]:
    """The activity rows with a time and an id: the others can neither be put in order nor remembered as seen."""
    out = []
    for r in rows:
        try:
            _epoch(r.get("createdAt"))
            if not isinstance(r.get("id"), str):
                raise SourceError("an activity row without an id")
            out.append(r)
        except SourceError as e:
            skips.add(_label(r, what), e)
    return out


def _label(r: dict, what: str) -> str:
    d = r.get("details") if isinstance(r.get("details"), dict) else {}
    return str(d.get("identifier") or r.get("entityId") or r.get("id") or f"a row of {what}")


@dataclass
class Result:
    items: list[Item]
    state: dict
    gap: bool
    stats: dict = field(default_factory=dict)


def _apply(issue: dict, r: dict) -> None:
    """One issue row onto the tracked issue (rows applied oldest first)."""
    at = _epoch(r.get("createdAt"))
    d = r.get("details") if isinstance(r.get("details"), dict) else {}
    issue["last_activity_at"] = max(issue.get("last_activity_at") or 0, at)
    if isinstance(d.get("identifier"), str) and d["identifier"]:
        issue["identifier"] = d["identifier"]
    action = r.get("action")
    status = None
    if action == "issue.created":
        issue["created_seen"] = True
        if isinstance(d.get("title"), str):
            issue["title"] = d["title"]
        if "assigneeAgentId" in d:
            issue["assignee_agent_id"] = d.get("assigneeAgentId")
        status = d.get("status") if isinstance(d.get("status"), str) else issue.get("status") or "todo"
    elif action == "issue.updated":
        changes = d.get("changes") if isinstance(d.get("changes"), dict) else {}
        if "description" in d or "description" in changes:
            issue.pop("text_read", None)  # edited: read it again
        previous = d.get("_previous") if isinstance(d.get("_previous"), dict) else {}
        if isinstance(changes.get("status"), dict) and isinstance(changes["status"].get("to"), str):
            status = changes["status"]["to"]
        elif "status" in previous and isinstance(d.get("status"), str):
            status = d["status"]  # recovery resolution: status with _previous, no changes
        # A bare details.status with no transition can echo on unrelated updates: ignored.
        if isinstance(changes.get("assigneeAgentId"), dict) and "to" in changes["assigneeAgentId"]:
            issue["assignee_agent_id"] = changes["assigneeAgentId"]["to"]
        if isinstance(changes.get("title"), dict) and isinstance(changes["title"].get("to"), str):
            issue["title"] = changes["title"]["to"]
        moved = changes.get("projectId")
        if isinstance(moved, dict) and "to" in moved:
            to = moved["to"]
            issue["project_id"] = to if isinstance(to, str) and re.fullmatch(UUID, to) else None
    if status is not None:
        issue["status"] = status
        if status == "blocked":
            issue["blocked_seen"] = True
        issue["closed_at"] = at if status in CLOSED else None


def _read_issues(get: Getter, wanted: list[tuple[str, str]], skips: Skips) -> dict[str, dict]:
    """`(company id, issue id)` pairs -> each issue as Paperclip has it. An issue the key cannot see, or whose row
    cannot be read, is left out."""
    found: dict[str, dict] = {}
    by_company: dict[str, list[str]] = {}
    for cid, uid in wanted:
        by_company.setdefault(cid, []).append(uid)
    for cid, uids in by_company.items():
        for k in range(0, len(uids), TEXT_IDS):
            part = uids[k:k + TEXT_IDS]
            data = get(f"/api/companies/{cid}/issues/chat-bootstrap", {"ids": ",".join(part)})
            for row in _list(data.get("items") if isinstance(data, dict) else None, "chat bootstrap", skips):
                issue = row.get("issue")
                if not isinstance(issue, dict) or issue.get("id") not in part \
                        or not isinstance(issue.get("description"), str | None):
                    named = (issue.get("identifier") or issue.get("id")) if isinstance(issue, dict) else None
                    skips.add(str(named or "an issue in chat bootstrap"), "unexpected Paperclip response (chat bootstrap)")
                    continue
                found[issue["id"]] = issue
    return found


def _read_cards(get: Getter, wanted: list[tuple[str, str]], stats: dict, skips: Skips) -> tuple[dict[str, dict], dict[str, list]]:
    """The issues of `wanted` as Paperclip has them, and the question cards on each. Ten per request, and a request
    that fails loses only its ten: they are left out of both, so the board keeps what it has. After CARD_FAILS_MAX
    failures the rest is left for the next run (each may have waited out its retries)."""
    found: dict[str, dict] = {}
    cards: dict[str, list] = {}
    by_company: dict[str, list[str]] = {}
    for cid, uid in wanted:
        by_company.setdefault(cid, []).append(uid)
    for cid, uids in by_company.items():
        for k in range(0, len(uids), TEXT_IDS):
            part = uids[k:k + TEXT_IDS]
            if stats["card_reads_failed"] >= CARD_FAILS_MAX:
                return found, cards
            seen: dict[str, list] = {}

            def keep(path, query):
                data = get(path, query)
                for row in data.get("items") or () if isinstance(data, dict) else ():
                    if isinstance(row, dict) and isinstance(row.get("issue"), dict) \
                            and isinstance(row.get("interactions"), list):
                        seen[row["issue"].get("id")] = row["interactions"]
                return data
            try:
                found |= _read_issues(keep, [(cid, uid) for uid in part], skips)
            except SourceError as e:
                stats["card_reads_failed"] += 1
                skips.add(f"question cards, request {stats['card_reads_failed']}", e)
                continue
            cards |= {uid: seen[uid] for uid in part if uid in seen}
    return found, cards


def collect(get: Getter, *, companies: dict, human: str, scope: str, extra, issue_url: str | None,
            closed_days: int, now: int, state: dict, approval_url: str | None = None,
            projects: dict | None = None, project_only=(), send_body: bool = False, questions: bool = False,
            human_users=(), answers: bool = False, skips: Skips | None = None) -> Result:
    """`companies` maps a company id to its project key; `projects` (optional) maps a Paperclip project id
    to a key that wins over its company's. An issue's project comes from the workspace made for it, or
    from an `issue.updated` row that moved it; until then it files under the company key.
    `project_only` lists companies that have no key of their own because the rest of their work is private: an
    issue of theirs is sent only when Paperclip itself, asked in this run, says it is in a mapped project, and
    their approvals (which name no project) are never read.
    `send_body` sends each issue's description once, and again after an edit: a payload without text keeps the text
    the Worker has, so the state only remembers that it was read.
    `questions` reads every open issue's question cards in each run (loopboard#5) and, with `human_users` (the
    owner's Paperclip user ids), who it is assigned to: an issue assigned to him waits on him (loopboard#4). The state
    keeps the ids of the cards sent, so one settled since is sent with its answer, also when its issue closed.
    `answers` sends with each card how it may be answered on the board (loopboard#73); the sync itself answers nothing.
    What cannot be read (one row, one issue, one approval) is noted in `skips` and the rest is returned."""
    skips = Skips() if skips is None else skips
    get = guarded(get)
    projects = projects or {}
    st = copy.deepcopy(state) if state else {}
    st.setdefault("version", 1)
    seen_by_company = st.setdefault("companies", {})
    issues = st.setdefault("issues", {})
    approvals = st.setdefault("approvals", {})
    pending = st.setdefault("backfill", [])
    issue_projects = st.setdefault("issue_projects", {}) if projects else st.get("issue_projects", {})
    stats = {"activity_rows": 0, "backfilled": 0, "gap_companies": [], "new_issues_per_day": {}}
    gap = False
    names: dict[str, str] = {}
    open_approvals: dict[str, dict] = {}

    for cid in [*companies, *project_only]:
        key = companies.get(cid)  # None: a project_only company
        base = f"/api/companies/{cid}"
        listed = _list(get(base + "/activity", {"limit": str(LIMIT), "entityType": "issue"}), "activity", skips)
        rows = _dated(listed, "activity", skips)
        seen = seen_by_company.get(cid) or {}
        last = seen.get("last_seen")
        last_ids = set(seen.get("last_ids") or ())
        last_at = _epoch(last) if last else None
        fresh = [r for r in rows if last_at is None or _epoch(r.get("createdAt")) > last_at
                 or (_epoch(r.get("createdAt")) == last_at and r.get("id") not in last_ids)]
        if last_at is not None and rows and len(listed) >= LIMIT and _epoch(rows[-1].get("createdAt")) > last_at:
            gap = True
            stats["gap_companies"].append(key or cid)
            skips.add(f"activity of {key or cid}", "more changes than one run can list, so some were missed")
        stats["activity_rows"] += len(fresh)
        for r in sorted(fresh, key=lambda r: _epoch(r.get("createdAt"))):
            if r.get("entityType") != "issue" or not isinstance(r.get("entityId"), str):
                continue
            uid = r["entityId"]
            known = issues.get(uid)
            if r.get("action") == "issue.created":
                if key is not None:
                    day = _iso(_epoch(r["createdAt"]))[:10]
                    per_day = stats["new_issues_per_day"].setdefault(key, {})
                    per_day[day] = per_day.get(day, 0) + 1
                if known is None:
                    known = issues[uid] = {"company_id": cid}
            if known is None:
                if uid not in pending:
                    pending.append(uid)
                continue
            if known.get("routine"):
                continue
            try:
                _apply(known, r)
            except MALFORMED as e:
                skips.add(_label(r, "activity"), e)
        if rows:
            newest = max(_epoch(r.get("createdAt")) for r in rows)
            top = [r for r in rows if _epoch(r.get("createdAt")) == newest]
            if last_at is None or newest > last_at:
                seen_by_company[cid] = {"last_seen": top[0]["createdAt"], "last_ids": sorted(r["id"] for r in top)}
            elif newest == last_at:
                seen_by_company[cid] = {"last_seen": last, "last_ids": sorted(last_ids | {r["id"] for r in top})}

        for a in _list(get(base + "/agents", {}), "agents", skips):
            if isinstance(a.get("id"), str) and isinstance(a.get("name"), str):
                names[a["id"]] = _name(a["name"])
        if key is None:
            continue
        for a in _list(get(base + "/approvals", {"status": "pending"}), "approvals", skips):
            if not isinstance(a.get("id"), str) or not isinstance(a.get("status"), str):
                skips.add(f"approval:{a.get('id') or '?'}", "its data could not be read")
            elif a["status"] == "pending":
                open_approvals[a["id"]] = {**a, "_company": cid}
        for pid in sorted(projects):
            for w in _list(get(base + "/execution-workspaces", {"projectId": pid, "status": "active"}),
                           "execution workspaces", skips):
                sid = w.get("sourceIssueId")
                if (w.get("projectId") == pid and w.get("companyId") in (cid, None)
                        and isinstance(sid, str) and re.fullmatch(UUID, sid)):
                    issue_projects[sid] = pid

    # Back-fill issues the feed shows only after their issue.created row: that issue's own activity.
    for uid in list(pending[:BACKFILL_MAX]):
        pending.remove(uid)
        if uid in issues or not re.fullmatch(UUID, uid):
            continue
        try:
            rows = _dated(_list(get(f"/api/issues/{uid}/activity", {}), "issue activity", skips), "issue activity", skips)
        except PaperclipUnreachable:
            raise
        except SourceError as e:
            if isinstance(e, PaperclipHTTPError) and 400 <= e.status < 500 and e.status not in (401, 429):
                skips.add(uid, e)  # Paperclip will not show it: reported once, and read again if it moves
            else:
                skips.failed_read(uid, e)
                pending.append(uid)  # at the end of the line, so one that never answers holds up no other
            continue
        stats["backfilled"] += 1
        cid = next((r.get("companyId") for r in rows if isinstance(r.get("companyId"), str)), None)
        issue = issues[uid] = {"company_id": cid}
        if not any(r.get("action") == "issue.created" for r in rows):
            issue["routine"] = True  # a routine execution issue has no issue.created row: out of scope
            continue
        for r in sorted(rows, key=lambda r: _epoch(r.get("createdAt"))):
            try:
                _apply(issue, r)
            except MALFORMED as e:
                skips.add(_label(r, "issue activity"), e)

    def recent(i: dict) -> bool:
        return (i.get("status") or "todo") not in CLOSED or (i.get("closed_at") or 0) >= now - closed_days * 86400

    # Asked again every run, never remembered: a move the feed's gap swallowed must not send a private issue.
    asked = [(i["company_id"], uid) for uid, i in issues.items()
             if i.get("company_id") in project_only and i.get("created_seen") and i.get("identifier") and recent(i)]
    private = _read_issues(get, asked, skips)
    if project_only:
        stats["left_out"] = 0

    now_there: dict[str, dict] = {}
    on_issue: dict[str, list] = {}
    if questions:
        stats.update(cards=0, card_reads_failed=0, assigned=0, status_corrected=0)
        ask = [(uid, i) for uid, i in issues.items()
               if (i.get("company_id") in companies or i.get("company_id") in project_only) and i.get("created_seen")
               and i.get("identifier") and not i.get("routine")
               and ((i.get("status") or "todo") not in CLOSED or i.get("cards"))]
        ask.sort(key=lambda x: -(x[1].get("last_activity_at") or 0))
        now_there, on_issue = _read_cards(get, [(i["company_id"], uid) for uid, i in ask[:CARD_ISSUES_MAX]], stats, skips)
        for uid, there in now_there.items():
            i, status = issues[uid], there.get("status")
            i["assignee_user_id"] = there.get("assigneeUserId")
            # The feed can miss a change (its gap, or a close that writes no status row): the issue as it is now wins,
            # or one closed there would stay open, and wait on him, for good. It counts as closed from now, so it is still sent for `closed_days`.
            if status in CATEGORY and status != (i.get("status") or "todo"):
                i["status"], i["closed_at"] = status, now if status in CLOSED else None
                stats["status_corrected"] += 1

    items: list[Item] = []
    sent: list[tuple[str, dict, Item]] = []
    extra = set(extra or ())

    def add_issue(uid: str, i: dict) -> None:
        cid = i.get("company_id")
        if cid not in companies and cid not in project_only:
            return
        if i.get("routine") or not i.get("created_seen") or not i.get("identifier"):
            return
        if cid in project_only:
            if not recent(i):
                return
            key = projects.get(private.get(uid, {}).get("projectId"))
            if key is None:
                stats["left_out"] += 1
                return
        else:
            key = projects.get(i.get("project_id") or issue_projects.get(uid)) or companies[cid]
        if scope == "v1" and i["identifier"] not in extra and not i.get("blocked_seen"):
            return
        status = i.get("status") or "todo"
        if status not in CATEGORY:
            raise SourceError(f"unknown status: {status}")
        if not recent(i):
            return
        ident = i["identifier"]
        agent = i.get("assignee_agent_id")
        owner = f"agent:{names.get(agent) or _name(agent[:8])}" if isinstance(agent, str) and agent else None
        is_open = status not in CLOSED
        his = bool(questions and is_open and i.get("assignee_user_id") and i["assignee_user_id"] in human_users)
        item = Item(
            source=SOURCE, external_id=ident[:200], title=(i.get("title") or ident).strip()[:300] or ident,
            url=issue_url.replace("{identifier}", urllib.parse.quote(ident)) if issue_url else None,
            status_category=CATEGORY[status], raw_status=status, owner=owner,
            waiting_on=(f"human:{human}" if his else owner or f"source:{SOURCE}") if is_open else None,
            blocked_reason="other" if status == "blocked" else None, next_step=None, project_key=key,
            epic_key=None, last_activity_at=_iso(i.get("last_activity_at") or now), own_task=True,
            task_refs=[ident] if REF.fullmatch(ident) else None)
        if uid in on_issue:
            cards, settled = paperclip_cards.of_issue(on_issue[uid], url=item.url, known=set(i.get("cards") or ()),
                                                      human=human, users=human_users, names=names,
                                                      answers=answers)
            item.cards, item.settled_cards = (cards if is_open else []), settled or None
            stats["cards"] += len(item.cards)
            i.pop("cards", None)
            if item.cards:
                i["cards"] = [c["id"] for c in item.cards]
        if his:
            stats["assigned"] += 1
        items.append(item)
        sent.append((uid, i, item))

    for uid, i in sorted(issues.items(), key=lambda kv: (str(kv[1].get("identifier") or ""), kv[0])):
        try:
            add_issue(uid, i)
        except (SourceError, *MALFORMED) as e:
            skips.add(i.get("identifier") or uid, e)

    if send_body:
        due = [(uid, i, item) for uid, i, item in sent if not i.get("text_read")]
        due.sort(key=lambda x: x[1].get("status") in CLOSED)  # open issues first
        due = due[:TEXT_MAX]
        read = private | now_there
        read |= _read_issues(get, [(i["company_id"], uid) for uid, i, _ in due if uid not in read], skips)
        texts = 0
        for uid, i, item in due:
            if uid in read:
                item.body = clean_body(read[uid].get("description"))
                i["text_read"] = True
                texts += 1
        stats["texts"] = texts

    for aid, a in sorted(open_approvals.items()):
        key = companies[a["_company"]]
        try:
            question = _approval_question(a)
            at = max(_epoch(a.get("updatedAt") or a.get("createdAt")), 0)
        except (SourceError, *MALFORMED) as e:
            skips.add(f"approval:{aid}", e)
            continue
        approvals[aid] = {"company_id": a["_company"], "title": question, "last_activity_at": at}
        items.append(_approval_item(aid, question, key, human=human, status="todo", raw="pending",
                                    at=at, url=approval_url))
    # An approval no longer listed is closed, but only by a run that read everything: a skipped one is not gone.
    for aid in sorted(set(approvals) - set(open_approvals)) if not skips else ():
        a = approvals[aid]
        key = companies.get(a.get("company_id"))
        del approvals[aid]  # sent once as done, then forgotten
        if key is None:
            continue
        items.append(_approval_item(aid, a.get("title") or "Paperclip approval", key, human=human,
                                    status="done", raw="resolved", at=now, url=approval_url))
    skips.require(len(items) + stats.get("left_out", 0))
    return Result(items=items, state=st, gap=gap, stats=stats)


def keep_refused(state: dict, before: dict, refused: set[str]) -> None:
    """What the server refused was not stored, so the state must not say it was sent: an issue's text and the question
    cards it had go again, and a closed approval is sent as done once more."""
    old_issues, old_approvals = before.get("issues") or {}, before.get("approvals") or {}
    for uid, i in state.get("issues", {}).items():
        if i.get("identifier") in refused:
            i.pop("text_read", None)
            if cards := sorted(set(i.get("cards") or ()) | set(old_issues.get(uid, {}).get("cards") or ())):
                i["cards"] = cards
    for aid, a in old_approvals.items():
        if f"approval:{aid}" in refused:
            state.setdefault("approvals", {}).setdefault(aid, a)


def _approval_question(a: dict) -> str:
    payload = a.get("payload") if isinstance(a.get("payload"), dict) else {}
    title = payload.get("title")
    if isinstance(title, str) and title.strip():
        q = title.strip()
    elif a.get("type") == "hire_agent" and isinstance(payload.get("name"), str) and payload["name"].strip():
        q = f"Hire agent: {payload['name'].strip()}"
    else:
        q = str(a.get("type") or "approval").replace("_", " ").capitalize()
    return " ".join(q.split())[:300]


def _approval_item(aid: str, question: str, key: str, *, human: str, status: str, raw: str, at: float,
                   url: str | None) -> Item:
    return Item(source=SOURCE, external_id=f"approval:{aid}", title=question, question=question,
                url=url.replace("{id}", urllib.parse.quote(aid)) if url else None,
                status_category=status, raw_status=raw, owner=None,
                waiting_on=f"human:{human}" if status == "todo" else None, blocked_reason=None, next_step=None,
                project_key=key, epic_key=None, last_activity_at=_iso(at), answer_how=ANSWER_HOW,
                reply_code=f"pc:{aid[:8]}")
