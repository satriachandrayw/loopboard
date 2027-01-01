"""Answering a question in words on the board, or writing to its agent first (docs/api.md, "Answering a question in words")."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from loopboard import questions
from loopboard.app import (get_answer_enabled, get_bump_agents, get_front_desk, get_now, get_nudge_enabled, get_paperclip_notes,
                           get_repo)
from loopboard.auth import Principal, require
from loopboard.routes.gateway import binding

router = APIRouter()


class QuestionMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["answer", "ask"]
    text: str = Field(min_length=1, max_length=questions.TEXT_MAX)
    question: str = Field(min_length=1, max_length=2000)  # the words he saw: other words by now are another question
    code: str | None = Field(default=None, max_length=80)  # an `ask` about a question with a decision

    @field_validator("text", mode="before")
    @classmethod
    def _typed(cls, v):
        return v.replace("\r\n", "\n").strip() if isinstance(v, str) else v


async def _state(request: Request, repo, table: str, key: str, code: str | None, now: int) -> tuple[dict, dict | None, dict | None, str | None]:
    """(the subject, its question as `{question, code, answerable, choices}`, who gets it, why nothing can be sent)."""
    s = await questions.subject(repo, table, key, now)
    if s is None:
        raise HTTPException(404, f"{table[:-1]} {key} not found")
    if code is not None:
        d = await repo.first("select reply_code, question from decisions where reply_code = ? and status = 'open'", (code,))
        q = d and {"question": d["question"], "code": code, "answerable": False, "choices": []}
    else:
        a = s["ask"]
        q = a and {"question": a["question"], "code": None if a["missing_question"] or a["auto"] else a["reply_code"],
                   "answerable": not a["missing_question"], "choices": s["choices"], **({"reason": why} if s["item"] and (why := questions.reason(s)) else {})}
    if not get_answer_enabled(request):
        return s, q, None, "answers_off"
    if not get_nudge_enabled(request):  # the same message as a nudge, so a runner that does not know it must not get one
        return s, q, None, "nudge_off"
    to = None if s["closed"] else questions.route(s, front_desk=get_front_desk(request), agents=get_bump_agents(request),
                                                  notes=key.rsplit("-", 1)[0] in get_paperclip_notes(request))
    return s, q, to, None if to else "closed" if s["closed"] else "no_road"


def _shown(p: Principal, q: dict | None, to: dict | None, why: str | None) -> dict:
    why = why or (None if p.is_human else "owner_only")
    return {**(q or {"question": None, "code": None, "answerable": False, "choices": []}),
            "to": {k: to[k] for k in ("agent", "through")} if to else None, "can_send": q is not None and to is not None and why is None,
            **({"why": why} if why else {})}


async def _read(request, repo, table, key, code, p, now):
    s, q, to, why = await _state(request, repo, table, key, code, now)
    said = await questions.thread(repo, "epic_id" if table == "epics" else "task_id", s["id"], now) if q else []
    return {**_shown(p, q, to, why), "messages": [m for m in said if m["question"] == q["question"]]}


async def _send(request, repo, table, key, body: QuestionMessageIn, p, now):
    # Answering is the owner's act, as every message to an agent: a signed-in session (or a human token), never an agent's token.
    if not p.is_human:
        raise HTTPException(403, "answering needs a signed-in session")
    if body.kind == "answer" and body.code is not None:
        raise HTTPException(422, "a question with a decision is answered on its decision")
    s, q, to, why = await _state(request, repo, table, key, body.code, now)

    def conflict(error: str, status: int = 409):
        return JSONResponse({"error": error, "now": _shown(p, q, to, why)}, status_code=status)
    if to is None:
        return conflict(why)
    if q is None or " ".join(q["question"].split()) != " ".join(body.question.split()):
        last = await repo.first(f"select question from question_messages where {'epic_id' if table == 'epics' else 'task_id'} = ? and kind = 'answer' "
                                "and returned_at is null order by id desc limit 1", (s["id"],))
        return conflict("already_answered" if last and last["question"] == body.question else "changed")
    if body.kind == "answer" and not q["answerable"]:
        raise HTTPException(422, "no question is recorded, so there is nothing to answer")
    failed = await questions.send(repo, s, body.kind, q["question"], q["code"], body.text, to, base=str(request.base_url), who=f"human:{p.name}",
                                  actor=p.name, now=now, binding=binding(request))
    if failed:
        return conflict(failed, 503 if failed == "no_answer" else 409)
    return (await questions.thread(repo, "epic_id" if table == "epics" else "task_id", s["id"], now))[0]


@router.get("/api/tasks/{key}/question")
async def task_question(key: str, request: Request, code: str | None = Query(None, max_length=80), p: Principal = require("read"),
                        repo=Depends(get_repo), now: int = Depends(get_now)):
    return await _read(request, repo, "tasks", key, code, p, now)


@router.post("/api/tasks/{key}/question", status_code=201)
async def answer_task(key: str, body: QuestionMessageIn, request: Request, p: Principal = require("write"), repo=Depends(get_repo),
                      now: int = Depends(get_now)):
    return await _send(request, repo, "tasks", key, body, p, now)


@router.get("/api/epics/{key}/question")
async def epic_question(key: str, request: Request, code: str | None = Query(None, max_length=80), p: Principal = require("read"),
                        repo=Depends(get_repo), now: int = Depends(get_now)):
    return await _read(request, repo, "epics", key, code, p, now)


@router.post("/api/epics/{key}/question", status_code=201)
async def answer_epic(key: str, body: QuestionMessageIn, request: Request, p: Principal = require("write"), repo=Depends(get_repo),
                      now: int = Depends(get_now)):
    return await _send(request, repo, "epics", key, body, p, now)
