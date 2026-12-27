"""Answering a question with a form on the board: a question card (loopboard#73), or a question of a gateway source (docs/api.md)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from loopboard import card_answers, commands, reads, source_answers
from loopboard.app import get_answer_enabled, get_now, get_paperclip_answers, get_repo
from loopboard.auth import Principal, require
from loopboard.routes.gateway import binding

router = APIRouter()
TYPED_MAX = 1000


def _typed(v):
    return v.replace("\r\n", "\n").strip() or None if isinstance(v, str) else v


class QuestionAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=200)
    options: list[str] = Field(default_factory=list, max_length=40)
    text: str | None = Field(default=None, max_length=TYPED_MAX)

    _text = field_validator("text", mode="before")(_typed)


class CardAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_seq: int = Field(ge=0)
    action: Literal["accept", "reject", "respond"]
    options: list[str] = Field(default_factory=list, max_length=40)
    reason: str | None = Field(default=None, max_length=TYPED_MAX)
    answers: list[QuestionAnswerIn] = Field(default_factory=list, max_length=8)

    _reason = field_validator("reason", mode="before")(_typed)


async def _view(repo, code: str, projects) -> dict:
    out = await reads.decision_views(repo, "d.reply_code = ?", (code,), with_seq=True)
    await card_answers.attach(repo, out, projects)
    return out[0]


@router.post("/api/decisions/{reply_code}/card-answer")
async def card_answer(reply_code: str, body: CardAnswerIn, request: Request, p: Principal = require("write"),
                      repo=Depends(get_repo), now: int = Depends(get_now)):
    if get_answer_enabled(request) and (d := await source_answers.question(repo, reply_code)) is not None:
        return await _to_source(d, body, request, p, repo, now)
    projects = get_paperclip_answers(request)
    if not projects:
        raise HTTPException(404, "not found")  # switched off, the route is not there
    # The owner's act, as every message to a runner: a signed-in session (or a human token), never an agent's token.
    if not p.is_human:
        raise HTTPException(403, "answering needs a signed-in session")
    d = await repo.first("select status, seq from decisions where reply_code = ?", (reply_code,))
    if d is None:
        raise HTTPException(404, f"decision {reply_code} not found")

    async def conflict(code: str):
        return JSONResponse({"error": code, "decision": await _view(repo, reply_code, projects)}, status_code=409)
    if d["status"] != "open":
        return await conflict("already_answered")
    row = (await card_answers.answerable(repo, [reply_code], projects)).get(reply_code)
    if row is None:
        return await conflict("answer_at_source")
    if row["seq"] != body.expected_seq:
        return await conflict("stale_seq")
    why = card_answers.refusal(card_answers.form_of(row), body)
    if why is not None:
        raise HTTPException(422, why)
    before = await repo.first("select max(id) as n from runner_messages where decision_id = ?", (row["id"],))
    await repo.batch(card_answers.answer_stmts(row, body, who=f"human:{p.name}", actor=p.name, now=now))
    after = await repo.first("select max(id) as n from runner_messages where decision_id = ?", (row["id"],))
    out = await _view(repo, reply_code, projects)
    if after["n"] == before["n"]:  # lost a race: another click or the sync moved it first
        return await conflict("stale_seq" if out["status"] == "open" else "already_answered")
    return out


async def _to_source(d: dict, body: CardAnswerIn, request: Request, p: Principal, repo, now: int):
    """A question of a gateway source. The gateway takes the answer first; without its yes nothing changes here."""
    if not p.is_human:
        raise HTTPException(403, "answering needs a signed-in session")
    code = d["reply_code"]

    async def view() -> dict:
        out = await reads.decision_views(repo, "d.reply_code = ?", (code,), with_seq=True)
        await source_answers.attach(repo, out, True)
        return out[0]

    async def conflict(error: str, status: int = 409):
        return JSONResponse({"error": error, "decision": await view()}, status_code=status)
    if d["status"] != "open":
        return await conflict("already_answered")
    c = source_answers.card(d)
    if c is None:
        return await conflict("answer_at_source")
    if d["seq"] != body.expected_seq:
        return await conflict("stale_seq")
    why = card_answers.refusal(c["form"], body)
    if why is not None:
        raise HTTPException(422, why)
    task = await repo.first("select key, summary from tasks where id = ?", (d["history_task"],))
    given = source_answers.command(d, c, body, who=f"human:{p.name}", task=task)
    status, got = await commands.give(binding(request), d["source"], given)
    if status != 200:
        # `no_answer`: it may be there or not. The same press again is the same answer, so nothing goes twice.
        refused = status in (404, 409, 422)
        return JSONResponse({"error": got["error"] if refused else "no_answer"}, status_code=409 if refused else 503)
    await source_answers.handed_over(repo, d, got, actor=p.name, now=now)
    out = await view()
    if got["answer"] != given["answer"]:  # an earlier press, whose reply was lost, had already gone with another choice
        return await conflict("already_answered")
    return out
