"""Deliver the owner's notes to Paperclip (docs/design-runner-queue.md § Notes to Paperclip, loopboard#72).

Loopboard queues a note and never calls Paperclip. This script pulls the `paperclip` queue, posts each note as one
comment on its issue, and says what became of it; later it brings the agent's first comment back as the reply. It is not
part of `loopboard sync`, which stays read-only: it has its own command, config section, switch and runner token.

    python -m loopboard_connectors.paperclip_notes --config PATH [--dry-run]

The login that posts can do far more than this needs, so the limit is here: `check_call` holds the full-match list of
what may be asked, every request passes it, and that login is used for the one POST only. Reads go with the sync's
read-only key, so an issue the board may not see cannot be written to either.

The script keeps no state. Each note has one fixed request id, and before anything else the issue's comments are read
for it: a note posted by a run that died before reporting back is found there and reported, whatever happened to the
issue since. Paperclip also returns the first comment when the same id is posted again.

With `answers = true` the same run also delivers his answers to question cards (paperclip_answers.py, loopboard#73).
Switched off, it never asks for them and refuses their call. An Ask to validate (`validate`, loopboard#111) is one comment as
well (paperclip_validate.py).

Each company has a table of its own ([[paperclip_notes.company]]): its id, its issue prefix, the projects whose tasks it works
on, its keys and its switch. A message goes to the one company whose prefix and project both fit, with that company's keys and
in that company only; one that fits none, or a company switched off, is not sent.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from typing import Any, Callable

from . import paperclip_answers, paperclip_validate
from .client import USER_AGENT, _NoRedirect
from .config import check_url, load_config, resolve_token
from .contract import ConfigError
from .paperclip import UUID, check_base_url

PREFIX = "From Loopboard: "
SECTION = "paperclip_notes"
MAX_AGE = 24 * 3600
REPLY_MAX = 4000
PAGE = 100
CLOCK_SLACK = 3600  # how far the two servers' clocks may differ when looking for a note's own comment
READ_ATTEMPTS = 2
TIMEOUT = 20
REF = re.compile(r"paperclip:([A-Za-z][A-Za-z0-9]{0,15}-[0-9]+)")
# A comment written as a review can approve the issue it is on. Paperclip turns a typed `\n` into a line break, so the
# words are refused wherever they stand, not only at the start of a line; a rejection in that format is refused too.
REVIEW = re.compile(r"#\s*review\s*:|kind\s*:\s*review\b.*decision\s*:|decision\s*:.*kind\s*:\s*review\b", re.I | re.S)

READS: tuple[tuple[re.Pattern, dict[str, re.Pattern]], ...] = (
    # The issue: the only issue read without side effects (paperclip.ROUTES says more).
    (re.compile(rf"/api/companies/{UUID}/issues/chat-bootstrap"), {"ids": re.compile(r"[A-Za-z][A-Za-z0-9]{0,15}-[0-9]+")}),
    (re.compile(rf"/api/issues/{UUID}/comments"),
     {"order": re.compile("asc|desc"), "limit": re.compile(str(PAGE)), "after": re.compile(UUID)}),
    (re.compile(rf"/api/companies/{UUID}/agents"), {}),
    # Whether a blocked issue still has an open blocker. It only reads, unlike the issue's own route.
    (re.compile(rf"/api/issues/{UUID}/diagnostics/blockers"), {}),
)
POST = re.compile(rf"/api/issues/{UUID}/comments")
PREFIX_KEY = re.compile(r"[A-Z][A-Z0-9]{0,15}")
PROJECT_KEY = re.compile(r"[A-Z][A-Z0-9]{1,9}")
OFF = "messages to this company are switched off"
PRESS = re.compile(rf"/api/issues/{UUID}/interactions/{UUID}/(accept|reject|respond)")


class Refused(Exception):
    """A call outside the list: a bug here, never sent."""


class Down(Exception):
    """Paperclip did not answer, or not in a way this script knows."""


class LoginRefused(Exception):
    pass


class BoardDown(Exception):
    """Loopboard did not take a call: the run ends, and the next one finds everything as it was."""


class NoSuchIssue(Exception):
    pass


class PostFailed(Exception):
    def __init__(self, state: str, reason: str, evidence: str):
        super().__init__(reason)
        self.state, self.reason, self.evidence = state, reason, evidence


def check_call(method: str, path: str, query: dict, body: dict | None, *, answers: bool = False) -> None:
    if method == "GET" and body is None:
        for pattern, allowed in READS:
            if pattern.fullmatch(path) and all(k in allowed and isinstance(v, str) and allowed[k].fullmatch(v)
                                               for k, v in query.items()):
                return
    if method == "POST" and POST.fullmatch(path) and not query and isinstance(body, dict) \
            and set(body) == {"body", "clientRequestId"} and str(body["body"]).startswith(PREFIX) \
            and not REVIEW.search(body["body"]) and re.fullmatch(UUID, str(body["clientRequestId"])):
        return
    if answers and method == "POST" and not query and (m := PRESS.fullmatch(path)) and paperclip_answers.allowed_body(m.group(1), body):
        return
    raise Refused(f"refused paperclip call: {method} {path}")


Send = Callable[[str, str, dict, dict], tuple[int, Any]]


def http_send(method: str, url: str, headers: dict, body: dict | None = None) -> tuple[int, Any]:
    """(status, JSON) of one request; status 0 when nothing answered. A redirect is answered, never followed, so a key
    is never forwarded."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", "User-Agent": USER_AGENT,
        **({"Content-Type": "application/json"} if data is not None else {}), **headers})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            status, raw = e.code, e.read()
        except (OSError, http.client.HTTPException):
            return e.code, None
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        return 0, None
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


class Paperclip:
    """One company (or the companies of a config without tables). `keep_status`: refuse every message that would change the
    issue's status or withdraw an open question; an Ask to validate is always refused then."""

    def __init__(self, base: str, read_key: str, post_key: str, companies: list[str], *, answers: bool = False,
                 prefix: str | None = None, projects=(), users=(), keep_status: bool = False, on: bool = True,
                 send=http_send, sleep=time.sleep):
        self.answers = answers
        self.prefix, self.projects, self.users, self.keep_status, self.on = prefix, frozenset(projects), users, keep_status, on
        self.base, self.companies = base.rstrip("/"), companies
        self._read, self._post = read_key, post_key
        self._send, self._sleep = send, sleep
        self._names: dict[str, str] | None = None

    def _call(self, key: str, method: str, path: str, query: dict | None = None, body: dict | None = None):
        check_call(method, path, query or {}, body, answers=self.answers)
        url = self.base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        return self._send(method, url, {"Authorization": f"Bearer {key}"}, body)

    def _get(self, path: str, **query: str):
        for attempt in range(1, READ_ATTEMPTS + 1):
            status, data = self._call(self._read, "GET", path, query)
            if status == 200 and data is not None:
                return data
            if status in (401, 403) or 300 <= status < 400:
                raise LoginRefused(f"read HTTP {status}")
            if status in (400, 404):
                raise NoSuchIssue
            if attempt < READ_ATTEMPTS:
                self._sleep(1)
        raise Down(f"read HTTP {status}" if status else "no answer")

    def takes(self, note: dict) -> bool:
        """Whether this message is for this company: its issue has the company's prefix and its task is in one of the
        company's projects."""
        return self.prefix is None or str(note.get("target")).startswith(f"paperclip:{self.prefix}-") and note.get("project") in self.projects

    def open_blocker(self, issue_id: str) -> bool:
        """Whether the issue waits for another one that is not done. What the login may not see counts as none."""
        try:
            data = self._get(f"/api/issues/{issue_id}/diagnostics/blockers")
        except NoSuchIssue:
            return False
        if not isinstance(data, dict):
            raise Down("unexpected answer (blockers)")
        ready, rows = data.get("readiness"), data.get("blockers")
        if isinstance(ready, dict) and isinstance(ready.get("unresolvedBlockerCount"), int):
            return ready["unresolvedBlockerCount"] > 0
        return any(isinstance(b, dict) and b.get("isUnresolved") is True for b in rows) if isinstance(rows, list) else False

    def row(self, ref: str) -> dict:
        """The issue as Paperclip has it now (`issue`, `interactions`), in one of the allowed companies; NoSuchIssue when
        the read-only account finds it in none."""
        for cid in self.companies:
            data = self._get(f"/api/companies/{cid}/issues/chat-bootstrap", ids=ref)
            rows = data.get("items") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                raise Down("unexpected answer (issue)")
            for row in rows:
                i = row.get("issue") if isinstance(row, dict) else None
                if isinstance(i, dict) and i.get("companyId") == cid and i.get("identifier") == ref \
                        and re.fullmatch(UUID, str(i.get("id"))) and isinstance(i.get("status"), str):
                    return row
        raise NoSuchIssue

    def comments(self, issue_id: str, *, order: str, after: str | None = None) -> list[dict]:
        data = self._get(f"/api/issues/{issue_id}/comments", order=order, limit=str(PAGE), **({"after": after} if after else {}))
        if not isinstance(data, list) or not all(isinstance(c, dict) and isinstance(c.get("id"), str) for c in data):
            raise Down("unexpected answer (comments)")
        return data

    def posted(self, issue_id: str, request_id: str, since: int) -> str | None:
        """The id of the comment a note already became, or None: the issue's comments, newest first, back to when the
        note was written."""
        after = None
        while True:
            page = self.comments(issue_id, order="desc", after=after)
            for c in page:
                if c.get("clientRequestId") == request_id:
                    return c["id"]
            if len(page) < PAGE or _epoch(page[-1].get("createdAt")) < since - CLOCK_SLACK or page[-1]["id"] == after:
                return None
            after = page[-1]["id"]

    def agents(self, company: str) -> dict[str, dict]:
        data = self._get(f"/api/companies/{company}/agents")
        if not isinstance(data, list):
            raise Down("unexpected answer (agents)")
        return {a["id"]: a for a in data if isinstance(a, dict) and isinstance(a.get("id"), str)}

    def agent_name(self, agent_id) -> str:
        if self._names is None:
            self._names = {i: str(a.get("name") or "") for c in self.companies for i, a in self.agents(c).items()}
        return (self._names.get(agent_id) or "The agent")[:100]

    def post(self, issue_id: str, text: str, request_id: str) -> str:
        """Post one comment, once: no second try in the same run. When it is not certain that Paperclip has it, the next
        run looks for it before posting again."""
        status, data = self._call(self._post, "POST", f"/api/issues/{issue_id}/comments",
                                  body={"body": PREFIX + text, "clientRequestId": request_id})
        data = data if isinstance(data, dict) else {}
        if status in (200, 201) and isinstance(data.get("id"), str):
            return data["id"]
        said = f"Paperclip answered HTTP {status}" if status else "no answer to the post"
        if status in (401, 403) or 300 <= status < 400:
            raise PostFailed("held", "login_refused", said)
        if status == 429:
            raise PostFailed("held", "paperclip_down", said)
        if status == 404:
            raise PostFailed("not_sent", "not_on_board", said)
        details = data.get("details")
        if status == 409 and isinstance(details, dict) and details.get("holdId"):
            raise PostFailed("not_sent", "issue_paused", "the issue is paused in Paperclip")
        if 400 <= status < 500 and status != 408:
            raise PostFailed("not_sent", "refused", said)
        raise PostFailed("held", "unsure", said)

    def press(self, issue_id: str, card_id: str, action: str, body: dict) -> dict | None:
        """Answer one card, once. Paperclip refuses a card that has an answer (409), so whatever is not a clear yes or a
        clear no is left to the next run, which reads the card first."""
        status, data = self._call(self._post, "POST", f"/api/issues/{issue_id}/interactions/{card_id}/{action}", body=body)
        data = data if isinstance(data, dict) else {}
        if status in (200, 201):
            return data
        said = f"Paperclip answered HTTP {status}" if status else "no answer to the press"
        if status == 401 or 300 <= status < 400:
            raise PostFailed("held", "login_refused", said)
        if status == 429:
            raise PostFailed("held", "paperclip_down", said)
        details = data.get("details")
        if status == 409 and isinstance(details, dict) and details.get("executionWorkspaceId"):
            raise PostFailed("held", "agent_busy", "the asking run is still saving its work")
        if 400 <= status < 500 and status not in (408, 409):
            raise PostFailed("not_sent", "refused", said)
        raise PostFailed("held", "unsure", said)


class Board:
    def __init__(self, base: str, token: str, *, send=http_send):
        self.base, self._token, self._send = base.rstrip("/") + "/api/runners/paperclip/messages", token, send

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        status, data = self._send(method, self.base + path, {"Authorization": f"Bearer {self._token}"}, body)
        if status != 200 or not isinstance(data, dict):
            raise BoardDown(f"Loopboard answered HTTP {status}" if status else "Loopboard did not answer")
        return data

    def notes(self, state: str) -> list[dict]:
        return self._call("GET", f"?state={state}").get("messages") or []

    def answers(self, state: str) -> list[dict]:
        """His answers to cards; the kind is checked, as a Worker that does not know the word would list notes."""
        rows = self._call("GET", f"?state={state}&kind=answer").get("messages") or []
        return [m for m in rows if m.get("kind") == "answer"]

    def validations(self, state: str) -> list[dict]:
        """His requests to validate. A Worker that does not know the word has none."""
        path = f"?state={state}&kind=validate"
        status, data = self._send("GET", self.base + path, {"Authorization": f"Bearer {self._token}"}, None)
        if status == 422:
            return []
        if status != 200 or not isinstance(data, dict):
            raise BoardDown(f"Loopboard answered HTTP {status}" if status else "Loopboard did not answer")
        return [m for m in data.get("messages") or [] if m.get("kind") == "validate"]

    def ack(self, mid: int, state: str, evidence: str, **more) -> dict:
        return self._call("POST", f"/{int(mid)}/ack", {"state": state, "evidence": evidence[:300], **more})


def _epoch(ts) -> float:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        raise Down("unexpected answer (a comment without a date)") from None


def request_id(note: dict) -> str:
    """The note's one fixed id at Paperclip. Its time is part of it, so a message id used again after a restored
    database is another note."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"loopboard-note:{note['id']}:{note['created_at']}"))


def why_not(note: dict, issue: dict, agents: Callable[[], dict], now: int, *, asker: str | None = None) -> tuple[str, str] | None:
    """(reason, evidence) when a note must not be posted. The agents are read last, right before the post. `asker`: the
    agent that put the card there, who gets an issue back that no agent has."""
    if note.get("on_board") is not True or issue.get("conversationAgentId"):
        return "not_on_board", "the issue is not on the board"
    if note.get("kind") in ("comment", "validate") and REVIEW.search(note["text"]):
        return "review_format", "the text is written as a review"
    if now - note["created_at"] > MAX_AGE:
        return "too_old", "it waited more than 24 hours"
    if issue["status"] in ("done", "cancelled"):
        return ("issue_done" if issue["status"] == "done" else "issue_canceled"), f"the issue is {issue['status']}"
    who = issue.get("assigneeAgentId") or asker
    if not who and note.get("kind") == "validate":
        return "no_agent", "no agent has the issue, so nobody would answer"
    if who:
        status = (agents().get(who) or {}).get("status")
        if status == "paused":
            return "agent_paused", "the agent is paused"
        if status in (None, "terminated", "pending_approval"):
            return "agent_off", f"the agent is {status or 'gone'}"
    return None


def _moves_blocked(issue: dict, paper: Paperclip) -> tuple[str, str] | None:
    """A person's message puts a blocked issue of an agent back to To do once nothing blocks it any more."""
    if issue["status"] == "blocked" and issue.get("assigneeAgentId") and not paper.open_blocker(issue["id"]):
        return "issue_blocked", "the issue is blocked with no open blocker, so a message would set it to To do"
    return None


def _withdrawn_by_comment(x) -> bool:
    """An open question card that Paperclip withdraws when a person comments."""
    p = x.get("payload") if isinstance(x, dict) else None
    return isinstance(p, dict) and x.get("status") == "pending" and p.get("supersedeOnUserComment") is True \
        and x.get("kind") != "connection_intent" and not (x.get("kind") == "request_confirmation" and (p.get("toolAction") or p.get("projectGitAuthorization")))


def would_change(row: dict, paper: Paperclip) -> tuple[str, str, str] | None:
    """(state, reason, evidence) when a comment would do more than say something: change the issue's status or withdraw a
    question. Read in the source of Paperclip 2026.1221.0, routes/issues.ts, POST /issues/:id/comments."""
    issue, cards = row["issue"], row.get("interactions")
    if not isinstance(cards, list):
        raise Down("unexpected answer (cards)")
    if any(_withdrawn_by_comment(x) for x in cards):
        return "not_sent", "card_waits", "a comment would withdraw the question that is open on the issue"
    if (no := _moves_blocked(issue, paper)) is not None:
        return "not_sent", *no
    if issue["status"] == "in_progress" and any(isinstance(r, dict) and r.get("status") == "scheduled_retry" and r.get("agentId") == issue.get("assigneeAgentId")
                                                for r in row.get("recentRuns") or ()):
        return "held", "agent_retry", "Paperclip is about to try the agent's last run again, and a comment would set the issue to To do"
    return None


def deliver(note: dict, paper: Paperclip, issue_url: str, now: int, *, dry: bool = False) -> tuple[str, str, dict]:
    """One note, or one Ask to validate -> the ack that says what became of it: (state, evidence, more)."""
    m = REF.fullmatch(str(note.get("target")))
    check = note.get("kind") == "validate"
    if m is None or not check and (note.get("kind") != "comment" or not str(note.get("text") or "").strip()):
        return "not_sent", "not a note this script can send", {"reason": "refused"}
    ref, rid = m.group(1), request_id(note)
    text = paperclip_validate.text(note) if check else note["text"]

    def sent(comment: str, evidence: str):
        return "delivered", evidence, {"link": f"{issue_url.replace('{identifier}', ref)}#comment-{comment}",
                                       "source_ref": f"{issue['id']}/{comment}"}
    try:
        row = paper.row(ref)
        issue = row["issue"]
        if (there := paper.posted(issue["id"], rid, note["created_at"])) is not None:
            return sent(there, "the comment was already there")
        no = why_not({**note, "text": text}, issue, lambda: paper.agents(issue["companyId"]), now)
        if no is not None:
            return "not_sent", no[1], {"reason": no[0]}
        if (check or paper.keep_status) and (change := would_change(row, paper)) is not None:
            return change[0], change[2], {"reason": change[1]}
        if dry:
            return "would_send", ref, {}
        try:
            return sent(paper.post(issue["id"], text, rid), "comment posted")
        except PostFailed as e:
            # Another run posted it a moment ago with the done-when as it was then: the same request, other words.
            if e.reason == "refused" and (there := paper.posted(issue["id"], rid, note["created_at"])) is not None:
                return sent(there, "the comment was already there")
            raise
    except NoSuchIssue:
        return "not_sent", "the issue is not on the board", {"reason": "not_on_board"}
    except PostFailed as e:
        return e.state, e.evidence, {"reason": e.reason}


def deliver_answer(note: dict, board: Board, paper: Paperclip, now: int, *, human: str, users, dry: bool = False):
    """One answer to a card -> its ack, or None when another run settled it (paperclip_answers.deliver)."""
    m = REF.fullmatch(str(note.get("target")))
    if m is None or not paperclip_answers.well_formed(note):
        return "not_sent", "not an answer this script can give", {"reason": "refused"}

    def again():
        return next((x for x in board.answers("queued") if x["id"] == note["id"]), None)

    def claim() -> bool:
        return board.ack(note["id"], "held", "about to answer the card", reason="unsure").get("state") == "queued"
    try:
        row = paper.row(m.group(1))
        if not isinstance(row.get("interactions"), list):
            raise Down("unexpected answer (cards)")
        issue = row["issue"]
        asker = next((c.get("createdByAgentId") for c in row["interactions"]
                      if isinstance(c, dict) and c.get("id") == note["card_answer"]["id"]), None)
        return paperclip_answers.deliver(
            note, row, again=again, claim=claim, press=paper.press, human=human, users=users, dry=dry,
            why_not=lambda: why_not(note, issue, lambda: paper.agents(issue["companyId"]), now, asker=asker)
            or (_moves_blocked(issue, paper) if paper.keep_status else None),
            names=lambda: {i: a.get("name") for i, a in paper.agents(issue["companyId"]).items()})
    except NoSuchIssue:
        return "not_sent", "the issue is not on the board", {"reason": "not_on_board"}
    except PostFailed as e:
        return e.state, e.evidence, {"reason": e.reason}


def _said(c: dict) -> str | None:
    """What an agent wrote in this comment itself. Paperclip's own notices in an agent's name (a workspace got ready) and
    its instant automatic answers are no reply."""
    shown, text = c.get("presentation"), c.get("body")
    if c.get("authorType") != "agent" or c.get("deletedAt") or c.get("fastResponseRequestId") \
            or (isinstance(shown, dict) and shown.get("kind") == "system_notice") or not isinstance(text, str):
        return None
    return text.strip() or None


def _reply(c: dict, text: str, paper: Paperclip) -> dict:
    return {"reply": text if len(text) <= REPLY_MAX else text[:REPLY_MAX - 1] + "…", "reply_by": paper.agent_name(c.get("authorAgentId"))}


def reply_to_answer(note: dict, paper: Paperclip) -> dict | None:
    """The first comment an agent wrote after the card was answered; None while there is none."""
    m = paperclip_answers.SOURCE_REF.fullmatch(str(note.get("source_ref")))
    if m is None:
        return None
    since, first, after = _epoch(m.group(2)), None, None
    while True:
        page = paper.comments(m.group(1), order="desc", after=after)
        for c in page:
            if _epoch(c.get("createdAt")) <= since:
                break
            if (text := _said(c)) is not None:
                first = (c, text)
        else:
            if len(page) == PAGE and page[-1]["id"] != after:
                after = page[-1]["id"]
                continue
        return _reply(*first, paper) if first else None


def reply_to(note: dict, paper: Paperclip) -> dict | None:
    """The agent's answer to a note or an Ask to validate, as the ack that brings it; None while there is none. A note takes the
    first comment an agent wrote after it, but never one that answers an Ask to validate."""
    m = re.fullmatch(rf"({UUID})/({UUID})", str(note.get("source_ref")))
    if m is None:
        return None
    said = [(c, text) for c in paper.comments(m.group(1), order="asc", after=m.group(2)) if (text := _said(c)) is not None]
    got = paperclip_validate.answer(note, said) if note.get("kind") == "validate" \
        else next((x for x in said if paperclip_validate.number(x[1]) is None), None)
    return _reply(*got, paper) if got else None


NAMES = {"answer": "answer", "validate": "request", "comment": "note"}


def run(board: Board, papers: list[Paperclip], issue_url: str, *, clock=time.time, dry: bool = False, human: str = "owner") -> dict:
    out: dict = {"queued": 0, "sent": 0, "held": 0, "not_sent": 0, "replies": 0}
    stop: dict[int, tuple[str, str]] = {}  # once Paperclip is down for one message of a company, the rest of that company is not tried
    answers = any(p.answers for p in papers if p.on)

    def whose(note: dict) -> Paperclip | None:
        """The one company a message goes to. None: no company fits it, or the one that does is switched off."""
        mine = [p for p in papers if p.takes(note)]
        return mine[0] if len(mine) == 1 and mine[0].on and (note.get("kind") != "answer" or mine[0].answers) else None

    waiting = sorted(board.validations("queued") + board.notes("queued"), key=lambda n: n["id"])
    if answers:
        his = board.answers("queued")
        out["answers"] = len(his)
        waiting = his + waiting  # an agent waits for an answer
    for note in waiting:
        out["queued"] += 1
        paper, more = whose(note), {}
        if paper is None:
            state, evidence, more = "not_sent", OFF, {"reason": "switched_off"}
        elif id(paper) not in stop:
            try:
                got = deliver_answer(note, board, paper, int(clock()), human=human, users=paper.users, dry=dry) if note.get("kind") == "answer" \
                    else deliver(note, paper, issue_url, int(clock()), dry=dry)
                if got is None:
                    continue
                state, evidence, more = got
            except LoginRefused as e:
                stop[id(paper)] = ("login_refused", str(e))
            except Down as e:
                stop[id(paper)] = ("paperclip_down", str(e))
        if paper is not None and (why := stop.get(id(paper))) is not None:
            if note.get("held_reason") == "unsure" and note.get("kind") == "answer":
                continue  # it may have been pressed: that must not be forgotten while Paperclip cannot say
            state, evidence, more = "held", why[1], {"reason": why[0]}
        if more.get("reason") in ("login_refused", "paperclip_down"):
            stop.setdefault(id(paper), (more["reason"], evidence))
        if dry:
            out.setdefault("would", []).append({"id": note["id"], "state": state, "why": more.get("reason")})
            continue
        board.ack(note["id"], state, evidence, **more)
        out["sent" if state == "delivered" else state] += 1
    for note in board.notes("delivered") + board.validations("delivered") + (board.answers("delivered") if answers else []):
        paper, kind = whose(note), note.get("kind")
        if paper is None or id(paper) in stop:
            continue
        try:
            reply = reply_to_answer(note, paper) if kind == "answer" else reply_to(note, paper)
            if reply is not None and not dry:
                board.ack(note["id"], "acted", "the agent's answer to the request" if kind == "validate"
                          else f"the agent's first comment after the {NAMES[kind]}", **reply)
            out["replies"] += reply is not None
        except NoSuchIssue:
            continue
        except LoginRefused as e:
            stop[id(paper)] = ("login_refused", str(e))
        except Down as e:
            stop[id(paper)] = ("paperclip_down", str(e))
    if stop:
        whys = {why for why, _ in stop.values()}
        out["stopped"] = "login_refused" if "login_refused" in whys else "paperclip_down"
        if named := sorted(p.prefix for p in papers if id(p) in stop and p.prefix):
            out["stopped_for"] = named
    return out


COMPANY_KEYS = {"id", "prefix", "projects", "enabled", "answers", "keep_status", "read_key_env", "post_key_env", "human_users"}


def _users(s: dict, where: str) -> list[str]:
    users = s.get("human_users", [])
    if not isinstance(users, list) or not all(isinstance(u, str) and u for u in users):
        raise ConfigError(f"{where} human_users must be a list of Paperclip user ids")
    return users


def company_tables(s: dict) -> list[dict]:
    """The [[paperclip_notes.company]] tables, checked, each with what it takes over from [paperclip_notes]."""
    tables, out = s.get("company"), []
    if not isinstance(tables, list) or not tables:
        raise ConfigError(f"[[{SECTION}.company]] must be a list of tables")
    if "companies" in s:
        raise ConfigError(f"[{SECTION}] takes companies or [[{SECTION}.company]] tables, not both")
    for n, t in enumerate(tables, 1):
        where = f"[[{SECTION}.company]] number {n}:"
        if not isinstance(t, dict) or set(t) - COMPANY_KEYS:
            raise ConfigError(f"{where} takes only {', '.join(sorted(COMPANY_KEYS))}")
        if not isinstance(t.get("id"), str) or not re.fullmatch(UUID, t["id"]):
            raise ConfigError(f"{where} id must be a lowercase company id")
        if not isinstance(t.get("prefix"), str) or not PREFIX_KEY.fullmatch(t["prefix"]):
            raise ConfigError(f"{where} prefix must be what the company's issues start with, such as OPS")
        if not isinstance(t.get("projects"), list) or not t["projects"] or not all(isinstance(p, str) and PROJECT_KEY.fullmatch(p) for p in t["projects"]):
            raise ConfigError(f"{where} projects must list Loopboard project keys")
        c = {"enabled": False, "keep_status": True, "answers": s.get("answers", False), "read_key_env": s.get("read_key_env"),
             "post_key_env": s.get("post_key_env"), "human_users": s.get("human_users", []), **t}
        for key in ("enabled", "answers", "keep_status"):
            if not isinstance(c[key], bool):
                raise ConfigError(f"{where} {key} must be true or false")
        for key in ("read_key_env", "post_key_env"):
            if c["enabled"] and (not isinstance(c[key], str) or not c[key]):
                raise ConfigError(f"{where} {key} is not set")
        _users(c, where)
        out.append(c)
    for key in ("id", "prefix"):
        if len({c[key] for c in out}) != len(out):
            raise ConfigError(f"[[{SECTION}.company]] two tables have the same {key}")
    return out


def settings(cfg: dict) -> dict | None:
    """The [paperclip_notes] section, checked; None while switched off, which is the default."""
    s = cfg.get(SECTION, {})
    on = s.get("enabled", False)
    if not isinstance(on, bool):
        raise ConfigError(f"[{SECTION}] enabled must be true or false")
    if not isinstance(s.get("answers", False), bool):
        raise ConfigError(f"[{SECTION}] answers must be true or false")
    if not on:
        return None
    for key in ("url", "issue_url") if "company" in s else ("url", "read_key_env", "post_key_env", "issue_url"):
        if not isinstance(s.get(key), str) or not s[key]:
            raise ConfigError(f"[{SECTION}] {key} is not set")
    check_base_url(s["url"])
    if "{identifier}" not in s["issue_url"] or not s["issue_url"].startswith(("https://", "http://")):
        raise ConfigError(f"[{SECTION}] issue_url must contain {{identifier}}")
    _users(s, f"[{SECTION}]")
    if "company" in s:
        return {**s, "company": company_tables(s)}
    companies = s.get("companies")
    if not isinstance(companies, list) or not companies or not all(isinstance(c, str) and re.fullmatch(UUID, c) for c in companies):
        raise ConfigError(f"[{SECTION}] companies must list the lowercase company ids notes may go to")
    if len(companies) > 1:
        raise ConfigError(f"[{SECTION}] more than one company needs [[{SECTION}.company]] tables, so that no message can reach the wrong one")
    # One company and no tables: a note goes as it did before the tables, an Ask to validate by the strict rule.
    return {**s, "company": [{"id": companies[0], "prefix": None, "projects": [], "enabled": True, "keep_status": False, "answers": s.get("answers", False),
                              "read_key_env": s["read_key_env"], "post_key_env": s["post_key_env"], "human_users": s.get("human_users", [])}]}


def main(argv=None, *, env=os.environ, send=http_send, clock=time.time, sleep=time.sleep) -> int:
    p = argparse.ArgumentParser(prog="loopboard-paperclip-notes")
    p.add_argument("--config", required=True)
    p.add_argument("--dry-run", action="store_true", help="read only: say what would be sent, post and report nothing")
    args = p.parse_args(argv)

    def say(**out) -> None:
        print(json.dumps({"script": "paperclip-notes", **out, "dry_run": args.dry_run}))
    try:
        cfg = load_config(args.config)
        s = settings(cfg)
        if s is None:
            say(off=True)
            return 0
        url = cfg.get("loopboard", {}).get("url")
        check_url(url)
        token = resolve_token(cfg, env)
        papers = []
        for c in s["company"]:
            keys = [env.get(c[k]) if c["enabled"] else "" for k in ("read_key_env", "post_key_env")]
            if c["enabled"] and not all(keys):
                raise ConfigError("a Paperclip key environment variable is not set")
            papers.append(Paperclip(s["url"], *keys, [c["id"]], answers=c["answers"], prefix=c["prefix"], projects=c["projects"],
                                    users=c["human_users"], keep_status=c["keep_status"], on=c["enabled"], send=send, sleep=sleep))
    except ConfigError as e:
        say(error=str(e))
        return 2
    try:
        out = run(Board(url, token, send=send), papers, s["issue_url"], clock=clock, dry=args.dry_run,
                  human=cfg.get("general", {}).get("human", "owner"))
    except BoardDown as e:
        say(error=str(e))
        return 1
    say(**out)
    return 1 if out.get("stopped") == "login_refused" else 0


if __name__ == "__main__":
    sys.exit(main())
