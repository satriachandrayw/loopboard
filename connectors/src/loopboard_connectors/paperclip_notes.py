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
Switched off, it never asks for them and refuses their call.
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

from . import paperclip_answers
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
)
POST = re.compile(rf"/api/issues/{UUID}/comments")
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
    def __init__(self, base: str, read_key: str, post_key: str, companies: list[str], *, answers: bool = False,
                 send=http_send, sleep=time.sleep):
        self.answers = answers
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

    def issue(self, ref: str) -> dict:
        return self.row(ref)["issue"]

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
    if note.get("kind") == "comment" and REVIEW.search(note["text"]):
        return "review_format", "the text is written as a review"
    if now - note["created_at"] > MAX_AGE:
        return "too_old", "it waited more than 24 hours"
    if issue["status"] in ("done", "cancelled"):
        return ("issue_done" if issue["status"] == "done" else "issue_canceled"), f"the issue is {issue['status']}"
    who = issue.get("assigneeAgentId") or asker
    if who:
        status = (agents().get(who) or {}).get("status")
        if status == "paused":
            return "agent_paused", "the agent is paused"
        if status in (None, "terminated", "pending_approval"):
            return "agent_off", f"the agent is {status or 'gone'}"
    return None


def deliver(note: dict, paper: Paperclip, issue_url: str, now: int, *, dry: bool = False) -> tuple[str, str, dict]:
    """One note -> the ack that says what became of it: (state, evidence, more)."""
    m = REF.fullmatch(str(note.get("target")))
    if m is None or note.get("kind") != "comment" or not str(note.get("text") or "").strip():
        return "not_sent", "not a note this script can send", {"reason": "refused"}
    ref, rid = m.group(1), request_id(note)

    def sent(comment: str, evidence: str):
        return "delivered", evidence, {"link": f"{issue_url.replace('{identifier}', ref)}#comment-{comment}",
                                       "source_ref": f"{issue['id']}/{comment}"}
    try:
        issue = paper.issue(ref)
        if (there := paper.posted(issue["id"], rid, note["created_at"])) is not None:
            return sent(there, "the comment was already there")
        no = why_not(note, issue, lambda: paper.agents(issue["companyId"]), now)
        if no is not None:
            return "not_sent", no[1], {"reason": no[0]}
        if dry:
            return "would_send", ref, {}
        return sent(paper.post(issue["id"], note["text"], rid), "comment posted")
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
            why_not=lambda: why_not(note, issue, lambda: paper.agents(issue["companyId"]), now, asker=asker),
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
    """The first comment an agent wrote after the note, as the ack that brings it; None while there is none."""
    m = re.fullmatch(rf"({UUID})/({UUID})", str(note.get("source_ref")))
    if m is None:
        return None
    for c in paper.comments(m.group(1), order="asc", after=m.group(2)):
        if (text := _said(c)) is not None:
            return _reply(c, text, paper)
    return None


def run(board: Board, paper: Paperclip, issue_url: str, *, clock=time.time, dry: bool = False, human: str = "owner", users=()) -> dict:
    out: dict = {"queued": 0, "sent": 0, "held": 0, "not_sent": 0, "replies": 0}
    stop: tuple[str, str] | None = None  # once Paperclip is down for one note, the rest is not tried
    waiting = board.notes("queued")
    if paper.answers:
        his = board.answers("queued")
        out["answers"] = len(his)
        waiting = his + waiting  # an agent waits for an answer
    for note in waiting:
        out["queued"] += 1
        if stop is None:
            try:
                got = deliver_answer(note, board, paper, int(clock()), human=human, users=users, dry=dry) if note.get("kind") == "answer" \
                    else deliver(note, paper, issue_url, int(clock()), dry=dry)
                if got is None:
                    continue
                state, evidence, more = got
            except LoginRefused as e:
                stop = ("login_refused", str(e))
            except Down as e:
                stop = ("paperclip_down", str(e))
        if stop is not None:
            if note.get("held_reason") == "unsure" and note.get("kind") == "answer":
                continue  # it may have been pressed: that must not be forgotten while Paperclip cannot say
            state, evidence, more = "held", stop[1], {"reason": stop[0]}
        if more.get("reason") in ("login_refused", "paperclip_down"):
            stop = stop or (more["reason"], evidence)
        if dry:
            out.setdefault("would", []).append({"id": note["id"], "state": state, "why": more.get("reason")})
            continue
        board.ack(note["id"], state, evidence, **more)
        out["sent" if state == "delivered" else state] += 1
    if stop is None:
        try:
            for note in board.notes("delivered") + (board.answers("delivered") if paper.answers else []):
                answer = note.get("kind") == "answer"
                try:
                    reply = reply_to_answer(note, paper) if answer else reply_to(note, paper)
                except NoSuchIssue:
                    continue
                if reply is not None and not dry:
                    board.ack(note["id"], "acted", f"the agent's first comment after the {'answer' if answer else 'note'}", **reply)
                out["replies"] += reply is not None
        except LoginRefused as e:
            stop = ("login_refused", str(e))
        except Down as e:
            stop = ("paperclip_down", str(e))
    if stop is not None:
        out["stopped"] = stop[0]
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
    for key in ("url", "read_key_env", "post_key_env", "issue_url"):
        if not isinstance(s.get(key), str) or not s[key]:
            raise ConfigError(f"[{SECTION}] {key} is not set")
    check_base_url(s["url"])
    if "{identifier}" not in s["issue_url"] or not s["issue_url"].startswith(("https://", "http://")):
        raise ConfigError(f"[{SECTION}] issue_url must contain {{identifier}}")
    companies = s.get("companies")
    if not isinstance(companies, list) or not companies or not all(isinstance(c, str) and re.fullmatch(UUID, c) for c in companies):
        raise ConfigError(f"[{SECTION}] companies must list the lowercase company ids notes may go to")
    users = s.get("human_users", [])
    if not isinstance(users, list) or not all(isinstance(u, str) and u for u in users):
        raise ConfigError(f"[{SECTION}] human_users must be a list of Paperclip user ids")
    return s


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
        keys = [env.get(s[k]) for k in ("read_key_env", "post_key_env")]
        if not all(keys):
            raise ConfigError("a Paperclip key environment variable is not set")
    except ConfigError as e:
        say(error=str(e))
        return 2
    try:
        out = run(Board(url, token, send=send), Paperclip(s["url"], *keys, s["companies"], answers=s.get("answers", False),
                                                                 send=send, sleep=sleep),
                  s["issue_url"], clock=clock, dry=args.dry_run, human=cfg.get("general", {}).get("human", "owner"),
                  users=s.get("human_users", []))
    except BoardDown as e:
        say(error=str(e))
        return 1
    say(**out)
    return 1 if out.get("stopped") == "login_refused" else 0


if __name__ == "__main__":
    sys.exit(main())
