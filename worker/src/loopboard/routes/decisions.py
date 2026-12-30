import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from loopboard import ask_tasks, card_answers, kinds, question_links, reads, source_answers
from loopboard import runner_queue as rq
from loopboard.app import get_answer_enabled, get_now, get_paperclip_answers, get_repo
from loopboard.auth import Principal, require
from loopboard.decisions import DECISION_STATUSES, answer_refusal, answer_value, transition
from loopboard.recompute import recompute_epics
from loopboard.model import EPIC_KEY, TASK_KEY
from loopboard.routes.writes import _json_only, _run

router = APIRouter()
RELAY_SCOPE = "answer:relay"
STATUS_FILTERS = (*reads.STATUS_GROUPS, *DECISION_STATUSES)


class DecisionLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    task_key: str | None = Field(default=None, pattern=f"{TASK_KEY}|{EPIC_KEY}")


class DecisionAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option: str | None = None
    text: str | None = None
    expected_seq: int | None = Field(default=None, ge=0)
    answered_by: str | None = Field(default=None, max_length=80, pattern=r"^human:[^\s][^\x00-\x1f]*$")


ACK_STATUS = {"decision.picked_up": "picked_up", "decision.done": "done", "decision.failed": "failed"}
# Delivery reports that leave the status: the answer reached the agent, or came after the agent's ask had closed.
REPORT_KINDS = ("decision.delivered", "decision.too_late")


class DecisionEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["decision.delivered", "decision.too_late", "decision.picked_up", "decision.done", "decision.failed"]
    evidence: str | None = Field(default=None, max_length=500)
    target_status: Literal["picked_up", "done", "failed"] | None = None

    @field_validator("evidence", mode="before")
    @classmethod
    def _strip(cls, v):
        if isinstance(v, str):
            return v.strip() or None
        return v

    @model_validator(mode="after")
    def _target_matches_kind(self):
        if self.target_status is not None and self.target_status != ACK_STATUS.get(self.kind):
            raise ValueError("target_status does not match kind")
        return self


async def answer_gate(request: Request):
    # Off unless the flag is on: the route does not exist for any caller, before auth is looked at.
    if not get_answer_enabled(request):
        raise HTTPException(404, "not found")


def _conflict(code, view, **extra):
    return JSONResponse({"error": code, "decision": view, **extra}, status_code=409)


@router.post("/api/decisions/{reply_code}/answer")
async def answer(reply_code: str, body: DecisionAnswerIn, _gate=Depends(answer_gate), p: Principal = require(RELAY_SCOPE),
                 repo=Depends(get_repo), now: int = Depends(get_now)):
    # Two principals may answer: the owner's Access session, or the one narrow relay token (exactly answer:relay).
    if p.kind == "access":
        if body.expected_seq is None:
            raise HTTPException(422, "expected_seq is required")
        if body.answered_by is not None:
            raise HTTPException(422, "answered_by is only for the relay")
        via, who = kinds.ON_BOARD, f"human:{p.name}"
    elif p.kind == "token" and p.scopes == frozenset({RELAY_SCOPE}):
        if body.answered_by is None:
            raise HTTPException(422, "answered_by is required for the relay")
        via, who = kinds.IN_CHAT, body.answered_by
    else:
        raise HTTPException(403, "answering needs a signed-in session or the answer:relay token")
    d = await repo.first("select id, status, options, seq, target, source, answer_url from decisions where reply_code = ?",
                         (reply_code,))
    if d is None:
        raise HTTPException(404, f"decision {reply_code} not found")

    async def view():
        [out] = await reads.decision_views(repo, "d.reply_code = ?", (reply_code,))
        return out

    if d["status"] != "open":
        return _conflict("already_answered", await view())
    # A decision owned by its target (a Kanban card, Paperclip issue, GitHub PR whose own connector sent it) is
    # answered there: nothing carries an owner's Loopboard answer to it. A Hermes ask's target is only where Hermes
    # posts the answer afterwards, so it is answered here. The relay's Telegram answer goes to the asking thread at
    # once, so it stays.
    if d["answer_url"] is not None or p.kind == "access" and reads.owned_by_target(d["target"], d["source"]):
        return _conflict("answer_at_source", await view())
    options = json.loads(d["options"] or "[]")
    refusal = answer_refusal(d["status"], body.option, body.text, options)
    if refusal is not None:
        raise HTTPException(422, refusal)
    if body.expected_seq is not None and d["seq"] != body.expected_seq:
        return JSONResponse({"error": "stale_seq", "seq": d["seq"], "decision": await view()}, status_code=409)
    # pick stays the agent's recommendation: his choice is the answer (and the event's option).
    value = answer_value(body.option, body.text, options)
    seq_guard, seq_args = ("and seq = ?", (body.expected_seq,)) if body.expected_seq is not None else ("", ())
    payload = {"option": body.option, "text": body.text, "expected_seq": body.expected_seq,
               "who": who.removeprefix("human:")}
    res = await repo.batch([
        ("update decisions set status = 'answered', answer = ?, answered_by = ?, answered_via = ?, "
         "answered_at = ?, status_at = ?, updated_at = ?, seq = (select coalesce(max(seq), 0) + 1 from decisions) "
         f"where id = ? and status = 'open' {seq_guard}",
         (value, who, via, now, now, now, d["id"], *seq_args)),
        ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
         "select ?, ?, ?, ?, 'decision.answered', ? where changes() > 0",
         (d["id"], now, p.name, via, json.dumps(payload, sort_keys=True))),
        # A Loopboard answer to a Hermes ask waits in the Hermes runner's queue (a Telegram answer reached the
        # asking thread already). Right after the event insert: it reads that insert's change count.
        *([rq.answer_stmt(d["id"], who=who, now=now)] if via == kinds.ON_BOARD else []),
        # The ask's own task closes done (it follows the stored status, so a lost race moves nothing wrong).
        *ask_tasks.task_stmts(reply_code, actor=p.name, via=via, now=now),
    ])
    mirror = await repo.first(f"select {ask_tasks.MIRROR_EPIC} from decisions d where d.id = ?", (d["id"],))
    if mirror and mirror["mirror_epic_id"]:
        await recompute_epics(repo, {mirror["mirror_epic_id"]}, actor=p.name, via=via, now=now)
    out = await view()
    if res and res[0] is not None:
        won = res[0] == 1
    else:  # the binding gave no change count: is the stored row this request's answer?
        won = (out["status"], out["answered_by"], out["answered_at"], out["answer"]) == ("answered", who, now, value)
    if not won:
        # Lost a race: the row is someone's answer already (or, still open, its seq moved on).
        if out["status"] == "open":
            cur = await repo.first("select seq from decisions where id = ?", (d["id"],))
            return JSONResponse({"error": "stale_seq", "seq": cur["seq"], "decision": out}, status_code=409)
        return _conflict("already_answered", out)
    return out


@router.get("/api/decisions")
async def mirror(since: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=200), offset: int = Query(0, ge=0),
                 unsorted: str | None = None, p: Principal = require("read"), repo=Depends(get_repo)):
    if unsorted == "1":
        return await reads.decisions_unsorted(repo, limit=limit, offset=offset)
    rows, cursor = await reads.decision_mirror(repo, since=since, limit=limit)
    return {"decisions": rows, "cursor": cursor}


@router.get("/api/decisions/{reply_code}")
async def get_one(reply_code: str, request: Request, p: Principal = require("read"), repo=Depends(get_repo)):
    d = await repo.first("select id, seq from decisions where reply_code = ?", (reply_code,))
    if d is None:
        raise HTTPException(404, f"decision {reply_code} not found")
    [out] = await reads.decision_views(repo, "d.reply_code = ?", (reply_code,))
    out["seq"] = d["seq"]
    rows = await repo.query("select at, actor, via, kind, payload from decision_events where decision_id = ? "
                            "order by at, id", (d["id"],))
    out["events"] = [{**r, "payload": json.loads(r["payload"])} for r in rows]
    await card_answers.attach(repo, [out], get_paperclip_answers(request))
    await source_answers.attach(repo, [out], get_answer_enabled(request))
    return out


@router.post("/api/decisions/{reply_code}/events")
async def decision_event(reply_code: str, body: DecisionEventIn, p: Principal = require("decision:ack"),
                         repo=Depends(get_repo), now: int = Depends(get_now)):
    # Delivery progress is a router's record, never an owner's act: a token only, whatever an Access session holds.
    if p.kind != "token":
        raise HTTPException(403, "delivery events need a decision:ack token")
    d = await repo.first("select id, status, status_at, seq from decisions where reply_code = ?", (reply_code,))
    if d is None:
        raise HTTPException(404, f"decision {reply_code} not found")

    async def view():
        [out] = await reads.decision_views(repo, "d.reply_code = ?", (reply_code,))
        return out

    if d["status"] == "open":
        return _conflict("not_answered", await view())
    if d["status"] not in ("answered", "picked_up"):
        raise HTTPException(422, f"decision is {d['status']}")
    payload = json.dumps({"evidence": body.evidence}, sort_keys=True)
    if body.kind in REPORT_KINDS:  # a delivery report: the status stays, recorded once per evidence
        new_status, status_at, evidence = d["status"], d["status_at"], None
        seen = await repo.first("select id from decision_events where decision_id = ? "
                                "and kind = ? and payload = ?", (d["id"], body.kind, payload))
        if seen is not None:
            return await view()
    else:
        new_status, status_at = ACK_STATUS[body.kind], now
        ok, why = transition(d["status"], new_status)
        if not ok or why == "unchanged":
            raise HTTPException(422, f"decision is {d['status']}, cannot record {body.kind}")
        if new_status == "picked_up":
            evidence = None
        else:
            evidence = body.evidence
            if evidence is None:
                raise HTTPException(422, f"{body.kind} needs evidence")
    res = await repo.batch([
        ("update decisions set status = ?, status_at = ?, updated_at = ?, "
         "outcome_evidence = coalesce(?, outcome_evidence), "
         "seq = (select coalesce(max(seq), 0) + 1 from decisions) where id = ? and seq = ? and status = ?",
         (new_status, status_at, now, evidence, d["id"], d["seq"], d["status"])),
        ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
         "select ?, ?, ?, 'api', ?, ? where changes() > 0",
         (d["id"], now, p.name, body.kind, payload)),
        # The decision's queued answer (runner queue) follows: delivered, then acted on.
        *([q] if (q := rq.decision_report_stmt(d["id"], body.kind, body.evidence, now)) else []),
    ])
    cur = await repo.first("select seq, status from decisions where id = ?", (d["id"],))
    if res and res[0] is not None:
        won = res[0] == 1
    else:  # the binding gave no change count: did the row's seq move on to this request's state?
        won = cur["seq"] != d["seq"] and cur["status"] == new_status
    if not won:
        return JSONResponse({"error": "stale_seq", "seq": cur["seq"], "decision": await view()}, status_code=409)
    return await view()


@router.put("/api/decisions/{reply_code}/link")
async def link(reply_code: str, body: DecisionLinkIn, p: Principal = require("write"), repo=Depends(get_repo),
               now: int = Depends(get_now)):
    # Filing is the owner's act: a signed-in Access session only, never a token an agent holds.
    if p.kind != "access":
        raise HTTPException(403, "filing needs a signed-in session")
    d = await repo.first(
        "select d.*, p.key as project_key, t.key as task_key, coalesce(e.key, te.key) as epic_key "
        "from decisions d left join projects p on p.id = d.project_id left join tasks t on t.id = d.task_id "
        "left join epics e on e.id = d.epic_id left join epics te on te.id = t.epic_id "
        "where d.reply_code = ?", (reply_code,))
    if d is None:
        raise HTTPException(404, f"decision {reply_code} not found")
    proj = await repo.first("select id, key from projects where key = ?", (body.project_key,))
    if proj is None:
        raise HTTPException(422, f"unknown project {body.project_key}")
    task_id = epic_id = None
    if body.task_key is not None:
        task = await repo.first("select id from tasks where key = ? and project_id = ?", (body.task_key, proj["id"]))
        if task is not None:
            task_id = task["id"]
        else:
            epic = await repo.first("select id from epics where key = ? and project_id = ?",
                                    (body.task_key, proj["id"]))
            if epic is None:
                raise HTTPException(422, f"unknown task {body.task_key} in project {body.project_key}")
            epic_id = epic["id"]
    same = (d["project_id"], d["task_id"], d["epic_id"], d["link_how"]) == (proj["id"], task_id, epic_id, "manual")
    if not same:
        # The mirror task follows the new link to its card's epic (#44): the epics it can touch, read before.
        epics = await repo.first(
            f"select {ask_tasks.MIRROR_EPIC}, (select epic_id from tasks where id = ?) as card_epic_id "
            "from decisions d where d.id = ?", (task_id, d["id"]))
        payload = {"from": {"project": d["project_key"], "task": d["task_key"] or d["epic_key"],
                            "link_how": d["link_how"]},
                   "to": {"project": proj["key"], "task": body.task_key, "link_how": "manual"}, "who": p.name}
        await repo.batch([
            ("update decisions set project_id = ?, task_id = ?, epic_id = ?, link_how = 'manual', updated_at = ?, "
             "seq = (select coalesce(max(seq), 0) + 1 from decisions) where reply_code = ?",
             (proj["id"], task_id, epic_id, now, reply_code)),
            ("insert into decision_events(decision_id, at, actor, via, kind, payload) "
             "values(?, ?, ?, 'api', 'decision.linked', ?)",
             (d["id"], now, p.name, json.dumps(payload, sort_keys=True))),
            *ask_tasks.project_stmts([reply_code], actor=p.name, via="api", now=now),
            *ask_tasks.epic_stmts([reply_code], actor=p.name, via="api", now=now),
        ])
        await recompute_epics(repo, {epics["mirror_epic_id"], epics["card_epic_id"], epic_id} - {None},
                              actor=p.name, via="api", now=now)
    [out] = await reads.decision_views(repo, "d.reply_code = ?", (reply_code,))
    return out


@router.post("/api/decisions/{reply_code}/link/undo")
async def undo_link(reply_code: str, request: Request, p: Principal = require("write"), repo=Depends(get_repo), now: int = Depends(get_now)):
    _json_only(request)
    if p.kind != "access":
        raise HTTPException(403, "filing needs a signed-in session")
    await _run(question_links.undo(repo, reply_code, actor=p.name, now=now))
    [out] = await reads.decision_views(repo, "d.reply_code = ?", (reply_code,))
    return out


@router.get("/api/projects/{project_key}/decisions")
async def project_log(project_key: str, status: str | None = None, q: str | None = None, before: int | None = None,
                      limit: int = Query(50, ge=1, le=200), p: Principal = require("read"), repo=Depends(get_repo)):
    if status is not None and status not in STATUS_FILTERS:
        raise HTTPException(422, f"status is one of {', '.join(STATUS_FILTERS)}")
    out = await reads.decision_log(repo, project_key=project_key, status=status, q=q, before=before, limit=limit)
    if out is None:
        raise HTTPException(404, f"project {project_key} not found")
    return {"decisions": out}
