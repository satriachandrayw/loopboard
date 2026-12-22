"""The runner queue's routes (docs/design-runner-queue.md, docs/api.md "Runner queue")."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from loopboard import runner_queue as rq
from loopboard.app import get_bump_agents, get_now, get_nudge_enabled, get_repo
from loopboard.auth import Principal, require
from loopboard.recompute import recompute_epics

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


class AckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["delivered", "acted"]
    evidence: str = Field(min_length=1, max_length=rq.EVIDENCE_MAX)
    reply: str | None = Field(default=None, max_length=rq.REPLY_MAX)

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
        return self


def runner_token():
    """The runner in the path, and a token holding exactly that runner's scope (an Access session holds none)."""
    deps = {r: require(rq.scope(r)).dependency for r in rq.RUNNERS}

    async def dep(request: Request) -> Principal:
        runner = request.path_params.get("runner")
        if runner not in deps:
            raise HTTPException(404, "unknown runner")
        return await deps[runner](request)

    return Depends(dep)


async def _task(repo, key: str) -> dict:
    t = await repo.first("select id, key, origin_item_id, merged_into, waiting_on, status, done_confirmed_at, "
                         "done_over_links_at, epic_id from tasks where key = ?", (key,))
    if t is None:
        raise HTTPException(404, f"task {key} not found")
    return t


def _awaiting(request: Request, t: dict, links: list[dict]) -> bool:
    """A task waiting for the owner's Confirm done takes a note (issue #36) only while both the nudge and the bump box
    are on; with either off, every read and refusal is the one before."""
    return get_nudge_enabled(request) and get_bump_agents(request) is not None and rq.awaits_confirm(t, links)


def _base(request: Request) -> str:
    return str(request.base_url)


@router.get("/api/tasks/{key}/messages")
async def task_messages(key: str, request: Request, p: Principal = require("read"), repo=Depends(get_repo)):
    t = await _task(repo, key)
    links = await rq.task_links(repo, t)
    # With the bump box on (BUMP_AGENTS), a task no runner record owns names who its nudge reaches, or why nobody;
    # with the nudge on too, so does a task waiting for the owner's Confirm done (issue #36).
    owner, bump = rq.bump_read(t, links, rq.owner_of(links, t["origin_item_id"]), get_bump_agents(request),
                               awaiting=_awaiting(request, t, links))
    msgs = await rq.views(repo, "m.task_id = ?", (t["id"],), order="m.created_at desc, m.id desc", limit=50,
                          base=_base(request))
    return {**owner, "review": rq.review_of(links, t), "can_send": p.is_human, "messages": msgs, **bump}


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
        if body.kind == "validate" and route["runner"] is None and review is not None:
            # Validating reads, never writes: a task no runner owns validates through its PR's runner.
            route = {**review, "tracked_only": False}
        elif route["tracked_only"]:
            raise HTTPException(409, "tracked_only")
        if route["runner"] is None and body.kind == "comment":
            # The bump box: a nudge on a task with no runner record goes to Hermes as the task itself.
            bump = rq.bump_of(t, get_bump_agents(request), awaiting=_awaiting(request, t, links))
            if bump is not None and bump["runner"]:
                route = {**route, "runner": bump["runner"], "target": bump["target"]}
        if route["runner"] is None:
            raise HTTPException(409, "no_runner")
        if "pr" not in route:
            route = {**route, "pr": None, "url": None, "relay": None}
    who = f"human:{p.name}"
    mid = await repo.execute(
        "insert into runner_messages(runner, kind, task_id, target, pr, pr_url, relay, text, created_by, created_at) "
        "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (route["runner"], body.kind, t["id"], route["target"], route["pr"], route["url"], route["relay"], body.text,
         who, now))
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
    [out] = await rq.views(repo, "m.id = ?", (mid,), base=_base(request))
    return out


@router.get("/api/runners/{runner}/messages")
async def pull(runner: str, request: Request, limit: int = Query(rq.PULL_MAX, ge=1, le=rq.PULL_MAX),
               p: Principal = runner_token(), repo=Depends(get_repo)):
    """What the runner has not taken yet, oldest first. A delivered message leaves the pull; the runner still
    acks it acted on later."""
    return {"messages": await rq.views(repo, "m.runner = ? and m.delivered_at is null and m.acted_at is null",
                                       (runner,), limit=limit, base=_base(request))}


@router.post("/api/runners/{runner}/messages/{mid}/ack")
async def ack(runner: str, mid: int, body: AckIn, request: Request, p: Principal = runner_token(),
              repo=Depends(get_repo), now: int = Depends(get_now)):
    m = await repo.first("select id, task_id from runner_messages where id = ? and runner = ?", (mid, runner))
    if m is None:
        raise HTTPException(404, f"message {mid} not found")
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
    [out] = await rq.views(repo, "m.id = ?", (mid,), base=_base(request))
    return out
