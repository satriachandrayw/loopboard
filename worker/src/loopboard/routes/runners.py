"""The runner queue's routes (docs/design-runner-queue.md, docs/api.md "Runner queue")."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from loopboard import card_answers, commands, kinds, questions
from loopboard import runner_queue as rq
from loopboard.app import (get_bump_agents, get_front_desk, get_now, get_nudge_enabled, get_paperclip_answers, get_paperclip_notes,
                           get_repo)
from loopboard.auth import Principal, require
from loopboard.recompute import recompute_epics
from loopboard.routes.gateway import binding

router = APIRouter()


def _clean(v):
    if isinstance(v, str):
        return " ".join(v.split()) or None
    return v


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["send_back", "revise", "cancel", "merge", "close", "validate", "comment"]
    text: str | None = Field(default=None, max_length=rq.TEXT_MAX)

    @field_validator("text", mode="before")
    @classmethod
    def _strip(cls, v):
        return _clean(v)

    @model_validator(mode="after")
    def _needs_text(self):
        if self.kind in rq.NEEDS_TEXT and not self.text:
            raise ValueError(f"{self.kind} needs a short text: what to change")
        return self


def _keep_lines(v):
    """A reply keeps its line breaks (one line per criterion); only the ends are trimmed."""
    if isinstance(v, str):
        return v.replace("\r\n", "\n").replace("\r", "\n").strip() or None
    return v


class FoundIn(BaseModel):
    """What the card already said when the script came to answer it (`card_answered`)."""
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=300)
    answered_by: str | None = Field(default=None, max_length=100, pattern=r"^(human|agent)(:.+)?$")
    answered_at: int | None = Field(default=None, ge=0)


class AckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["delivered", "acted", "held", "not_sent"]
    evidence: str = Field(min_length=1, max_length=rq.EVIDENCE_MAX)
    reply: str | None = Field(default=None, max_length=rq.REPLY_MAX)
    # The paperclip queue only (`only_paperclip`): the comment a note became, who replied, why it waits or was not sent
    link: str | None = Field(default=None, max_length=500, pattern=r"^https?://\S+$")
    source_ref: str | None = Field(default=None, min_length=1, max_length=100)
    reply_by: str | None = Field(default=None, min_length=1, max_length=100)
    reason: str | None = None
    found: FoundIn | None = None

    @field_validator("evidence", mode="before")
    @classmethod
    def _strip(cls, v):
        return _clean(v) or ""

    @field_validator("reply", mode="before")
    @classmethod
    def _trim(cls, v):
        return _keep_lines(v)

    @model_validator(mode="after")
    def _reply_when_acted(self):
        if self.reply is not None and self.state != "acted":
            raise ValueError("a reply comes with the acted ack")
        reasons = {"held": rq.HELD + rq.HELD_ANSWER, "not_sent": rq.NOT_SENT + rq.NOT_SENT_ANSWER}.get(self.state)
        if reasons is None and self.reason is not None:
            raise ValueError("a reason comes with the held or not_sent ack")
        if reasons is not None and self.reason not in reasons:
            raise ValueError(f"{self.state} needs one of the reasons {', '.join(reasons)}")
        if (self.found is not None) != (self.reason == "card_answered"):
            raise ValueError("card_answered, and only it, comes with what was found")
        return self

    @property
    def only_paperclip(self) -> bool:
        return self.state in ("held", "not_sent") or bool(self.link or self.source_ref or self.reply_by)


def runner_token():
    """The runner in the path, and a token holding exactly that runner's scope (an Access session holds none)."""
    deps = {r: require(rq.scope(r)).dependency for r in rq.QUEUES}

    async def dep(request: Request) -> Principal:
        runner = request.path_params.get("runner")
        if runner not in deps:
            raise HTTPException(404, "unknown runner")
        return await deps[runner](request)

    return Depends(dep)


async def _task(repo, key: str) -> dict:
    t = await repo.first("select id, key, origin_item_id, merged_into, waiting_on, status, done_confirmed_at, "
                         "done_over_links_at, epic_id, (select p.key from projects p where p.id = tasks.project_id) as project_key "
                         "from tasks where key = ?", (key,))
    if t is None:
        raise HTTPException(404, f"task {key} not found")
    return t


def _agents(request: Request) -> dict[str, str] | None:
    """BUMP_AGENTS, and the front-desk agent, which reads every message about a task itself (loopboard#130)."""
    agents = get_bump_agents(request)
    return agents if agents is None else {get_front_desk(request): kinds.FALLBACK, **agents}


def _awaiting(request: Request, t: dict, links: list[dict]) -> bool:
    """A task waiting for the owner's Confirm done takes a note (issue #36) only while both the nudge and the bump box
    are on; with either off, every read and refusal is the one before."""
    return get_nudge_enabled(request) and get_bump_agents(request) is not None and rq.awaits_confirm(t, links)


def _note(request: Request, t: dict, links: list[dict], owner: dict) -> dict | None:
    """Where a note on this Paperclip task goes (rq.note_of), or None while its project is not in PAPERCLIP_NOTES."""
    return rq.note_of(links, owner, t["origin_item_id"]) if t["project_key"] in get_paperclip_notes(request) else None


def _checked_there(request: Request, t: dict, links: list[dict], owner: dict) -> dict | None:
    """The same for an Ask to validate: a project takes one where it takes notes, so not while the nudge is off."""
    return _note(request, t, links, owner) if get_nudge_enabled(request) else None


def _base(request: Request) -> str:
    return str(request.base_url)


@router.get("/api/tasks/{key}/messages")
async def task_messages(key: str, request: Request, p: Principal = require("read"), repo=Depends(get_repo),
                        now: int = Depends(get_now)):
    t = await _task(repo, key)
    links = await rq.task_links(repo, t)
    # With the bump box on (BUMP_AGENTS), a task no runner record owns names who its nudge reaches, or why nobody;
    # with the nudge on too, so does a task waiting for the owner's Confirm done (issue #36).
    owner, bump = rq.bump_read(t, links, rq.owner_of(links, t["origin_item_id"]), _agents(request),
                               awaiting=_awaiting(request, t, links))
    msgs = await rq.views(repo, "m.task_id = ?", (t["id"],), order="m.created_at desc, m.id desc", limit=50,
                          base=_base(request), now=now)
    msgs = sorted([*msgs, *await commands.messages(repo, t)], key=lambda m: -m["created_at"])  # each list is newest first already
    note = _note(request, t, links, owner)
    return {**owner, "review": rq.review_of(links, t), "can_send": p.is_human, "messages": msgs, **bump,
            **({"note": note} if note else {})}


@router.post("/api/tasks/{key}/messages", status_code=201)
async def queue_message(key: str, body: MessageIn, request: Request, p: Principal = require("write"),
                        repo=Depends(get_repo), now: int = Depends(get_now)):
    # Sending work back is the owner's call: a signed-in session (or a human token), never an agent's token.
    if not p.is_human:
        raise HTTPException(403, "sending work back needs a signed-in session")
    if body.kind in rq.SWITCHED and not get_nudge_enabled(request):
        # The nudge ships switched off: a runner that does not know the kind would read it as a send-back.
        raise HTTPException(409, "nudge_off")
    t = await _task(repo, key)
    if t["merged_into"] is not None:
        raise HTTPException(409, "merged")
    links = await rq.task_links(repo, t)
    review = rq.review_of(links, t)
    if body.kind in rq.REVIEW_KINDS and review is not None:
        # About the task's open PR: to the runner whose open record owns the work, else Hermes (who relays a
        # Paperclip PR to Paperclip). Merging is only queued here; the runner merges, never Loopboard.
        route = review
    elif body.kind in ("merge", "close"):
        raise HTTPException(409, "no_review")
    else:
        route = rq.owner_of(links, t["origin_item_id"])
        check = _checked_there(request, t, links, route) if body.kind == "validate" else None
        if check is not None and (not check["closed"] and check["agent"] or review is None):
            # The agent that has the issue validates its own work (loopboard#111). With no such agent, or a closed issue,
            # the review's runner still can.
            if check["closed"] or not check["agent"]:
                raise HTTPException(409, check["closed"] or "no_agent")
            route = {**route, "runner": check["runner"], "target": check["target"]}
        elif body.kind == "validate" and route["runner"] is None and review is not None:
            # Validating reads, never writes: a task no runner owns validates through its PR's runner.
            route = {**review, "tracked_only": False}
        elif route["tracked_only"]:
            # A Paperclip task takes a note (loopboard#72), in the projects switched on for it, and nothing else.
            note = _note(request, t, links, route) if body.kind == "comment" else None
            if note is None:
                raise HTTPException(409, "tracked_only")
            if note["closed"]:  # a comment would reopen the issue
                raise HTTPException(409, note["closed"])
            route = {**route, "runner": note["runner"], "target": note["target"]}
        if route["runner"] is None and body.kind == "comment":
            # The bump box: a nudge on a task with no runner record goes to Hermes as the task itself.
            bump = rq.bump_of(t, _agents(request), awaiting=_awaiting(request, t, links))
            if bump is not None and bump["runner"]:
                route = {**route, "runner": bump["runner"], "target": bump["target"]}
        if route["runner"] is None:
            raise HTTPException(409, "no_runner")
        if "pr" not in route:
            route = {**route, "pr": None, "url": None, "relay": None}
    who = f"human:{p.name}"
    if route.get("declared") is not None:
        return await _by_gateway(repo, request, t, route, body, who=who, awaiting=body.kind == "comment" and _awaiting(request, t, links), p=p, now=now)
    row = (route["runner"], body.kind, t["id"], route["target"], route["pr"], route["url"], route["relay"], body.text, who, now)
    into = "insert into runner_messages(runner, kind, task_id, target, pr, pr_url, relay, text, created_by, created_at) "
    if body.kind == "validate" and route["runner"] == rq.CARRIED:
        # One at a time: each starts a run of the agent. A second tap while one waits sends nothing.
        waits, args = rq.validate_waits("?", now)
        [took] = await repo.batch([(into + f"select ?, ?, ?, ?, ?, ?, ?, ?, ?, ? where not {waits}", (*row, args[0], route["target"], *args[1:]))])
        if not took:
            raise HTTPException(409, "validate_waits")
        mid = (await repo.first("select max(id) as n from runner_messages where kind = 'validate' and target = ?", (route["target"],)))["n"]
    else:
        mid = await repo.execute(into + "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
    payload = {"kind": body.kind, "message": mid, "runner": route["runner"], "target": route["target"]}
    if route["pr"]:
        payload["pr"] = route["pr"]
    queued = [rq.event_stmt(t["id"], "task.message_queued", payload, actor=p.name, via="api", now=now),
              rq.moved_stmt(t["id"], now)]
    if body.kind == "comment" and _awaiting(request, t, links):
        # A note on a task waiting for his Confirm done says it is not done (issue #36): the task goes back to in
        # progress, waiting on its agent, until the agent reports done again. The status row goes first, so the
        # note stays the newest row of the task.
        await repo.batch([*rq.reopen_stmts(t, mid, actor=p.name, now=now), *queued])
        await recompute_epics(repo, {t["epic_id"]} - {None}, actor=p.name, via="api", now=now)
    else:
        await repo.batch(queued)
    [out] = await rq.views(repo, "m.id = ?", (mid,), base=_base(request), now=now)
    return out


async def _by_gateway(repo, request: Request, t: dict, route: dict, body: MessageIn, *, who: str, awaiting: bool, p: Principal, now: int):
    """Work of a source on the gateway: the gateway takes the command first and keeps the only line it waits in. What it said no to
    is not on the board, and after no reply the same press is the same command (commands.new_id)."""
    kind = rq.commands_word(body.kind)
    if kind not in route["declared"]:
        raise HTTPException(409, "not_accepted")
    c = {"kind": kind, "from": who, "record": route["record"], "text": body.text, "about": route["url"] if route["pr"] else None}
    c["id"] = await commands.new_id(repo, route["source"], t["id"], c)
    c["task"] = await rq.brief(repo, t["id"], _base(request))
    status, got = await commands.give(binding(request), route["source"], {k: v for k, v in c.items() if v is not None})
    if status != 200:
        raise HTTPException(status if status in (409, 503) else 409, got["error"])
    history = [*commands.history_stmts(t["id"], route["source"], got, now=now, actor=p.name), rq.moved_stmt(t["id"], now)]
    await repo.batch([*(rq.reopen_stmts(t, got["id"], actor=p.name, now=now) if awaiting else ()), *history])
    if awaiting:
        await recompute_epics(repo, {t["epic_id"]} - {None}, actor=p.name, via="api", now=now)
    return next(m for m in await commands.messages(repo, t) if m["command"] == got["id"])


@router.get("/api/runners/{runner}/messages")
async def pull(runner: str, request: Request, limit: int = Query(rq.PULL_MAX, ge=1, le=rq.PULL_MAX),
               state: Literal["queued", "delivered"] = "queued", kind: Literal["comment", "answer", "validate"] = "comment", p: Principal = runner_token(),
               repo=Depends(get_repo), now: int = Depends(get_now)):
    """What the runner has not taken yet, oldest first. A delivered message leaves the pull; the runner still
    acks it acted on later. The paperclip queue also lists its delivered notes that wait for the agent's reply
    (`state=delivered`), so its script keeps no list of its own; it hands out only what is of a project switched on. His answers to
    question cards (`kind=answer`, with their own switch) and his Asks to validate (`kind=validate`) come only when asked for, as
    a script that does not know them would send them as notes."""
    if runner == rq.CARRIED:
        projects = get_paperclip_answers(request) if kind == "answer" else get_paperclip_notes(request)
        if not projects:
            return {"messages": []}
        where = (f"m.runner = ? and m.kind = '{kind}' and m.acted_at is null and m.not_sent_at is null and t.project_id in "
                 "(select id from projects where key in (select value from json_each(?))) and ")
        on = json.dumps(sorted(projects))
        if state == "queued":
            msgs = await rq.views(repo, where + "m.delivered_at is null", (runner, on), limit=limit,
                                  base=_base(request))
            return {"messages": await rq.on_board(repo, msgs)}
        return {"messages": await rq.views(repo, where + "m.delivered_at > ?", (runner, on, now - rq.REPLY_WATCH),
                                           order="m.delivered_at desc", limit=limit, base=_base(request))}
    if state != "queued" or kind != "comment":
        raise HTTPException(422, "only the paperclip queue lists delivered messages or one kind")
    return {"messages": await rq.views(repo, "m.runner = ? and m.delivered_at is null and m.acted_at is null",
                                       (runner,), limit=limit, base=_base(request))}


@router.post("/api/runners/{runner}/messages/{mid}/ack")
async def ack(runner: str, mid: int, body: AckIn, request: Request, p: Principal = runner_token(),
              repo=Depends(get_repo), now: int = Depends(get_now)):
    m = await repo.first("select id, task_id, kind, decision_id from runner_messages where id = ? and runner = ?", (mid, runner))
    if m is None:
        raise HTTPException(404, f"message {mid} not found")
    if body.only_paperclip and runner != rq.CARRIED:
        raise HTTPException(422, "only the paperclip queue takes these")
    if runner == rq.CARRIED:
        return await _ack_note(repo, m, body, request, actor=p.name, now=now)
    if body.state == "delivered":
        change = ("update runner_messages set delivered_at = ?, delivered_evidence = ? "
                  "where id = ? and delivered_at is null and acted_at is null", (now, body.evidence, mid))
    else:
        change = ("update runner_messages set acted_at = ?, acted_evidence = ?, delivered_at = coalesce(delivered_at, ?), "
                  "delivered_evidence = coalesce(delivered_evidence, ?), reply = ? where id = ? and acted_at is null",
                  (now, body.evidence, now, body.evidence, body.reply, mid))
    stmts = [change]
    if m["task_id"] is not None:
        payload = {"message": mid, "evidence": body.evidence}
        if body.reply is not None:
            payload["reply"] = body.reply
        stmts.append(rq.event_stmt(m["task_id"], f"task.message_{body.state}", payload, actor=p.name, via="api",
                                   now=now, guard=True))
        if body.state == "acted":  # the agent's step, unlike a delivery; right after the event, on its change count
            stmts.append(rq.moved_stmt(m["task_id"], now, guard=True))
    await repo.batch(stmts)
    [out] = await rq.views(repo, "m.id = ?", (mid,), base=_base(request), now=now)
    return out


async def _ack_note(repo, m: dict, body: AckIn, request: Request, *, actor: str, now: int) -> dict:
    """What became of a note to Paperclip (loopboard#72). `held` says why it still waits and may repeat; it writes no
    event, since the script says it again on every run while Paperclip is down. `delivered` and `not_sent` each end the
    wait, whichever comes first; `acted` brings the agent's reply. None of them queues anything."""
    mid, waits = m["id"], "delivered_at is null and acted_at is null and not_sent_at is null"
    if m["kind"] != "answer" and body.reason in rq.HELD_ANSWER + rq.NOT_SENT_ANSWER:
        raise HTTPException(422, "only an answer to a card takes this reason")
    if body.state == "held":
        await repo.execute(f"update runner_messages set held_at = ?, held_reason = ? where id = ? and {waits}",
                           (now, body.reason, mid))
    else:
        if body.state == "delivered":
            change = ("update runner_messages set delivered_at = ?, delivered_evidence = ?, link = ?, source_ref = ? "
                      f"where id = ? and {waits}", (now, body.evidence, body.link, body.source_ref, mid))
        elif body.state == "not_sent":
            change = (f"update runner_messages set not_sent_at = ?, not_sent_reason = ? where id = ? and {waits}",
                      (now, body.reason, mid))
        else:
            change = ("update runner_messages set acted_at = ?, acted_evidence = ?, reply = ?, reply_by = ? "
                      "where id = ? and delivered_at is not null and acted_at is null",
                      (now, body.evidence, body.reply, body.reply_by, mid))
        stmts = [change]
        if m["task_id"] is not None:
            payload = {"message": mid, "evidence": body.evidence}
            payload |= {k: v for k in ("link", "reply", "reply_by", "reason") if (v := getattr(body, k)) is not None}
            if m["kind"] == "answer":
                payload["kind"] = "answer"  # sent, it is where the task stands (reads._last)
            stmts.append(rq.event_stmt(m["task_id"], f"task.message_{body.state}", payload, actor=actor, via="api",
                                       now=now, guard=True))
            if body.state == "acted":
                stmts.append(rq.moved_stmt(m["task_id"], now, guard=True))
        if m["kind"] == "answer" and body.state != "acted":
            stmts += card_answers.settle_stmts(m, body.state, reason=body.reason, found=body.found, actor=actor, now=now)
        await repo.batch(stmts)
        if body.state == "not_sent" and m["kind"] == "comment":
            await questions.settle(repo, now=now)  # an answer among them: its question is open again
    [out] = await rq.views(repo, "m.id = ?", (mid,), base=_base(request), now=now)
    return out
