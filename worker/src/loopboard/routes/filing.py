"""Filing suggestions and auto-filings (docs/design-auto-filing.md)."""
import json

from fastapi import APIRouter, Depends, Request

from loopboard import autofile
from loopboard.app import get_now, get_repo
from loopboard.auth import Principal, require
from loopboard.routes.writes import _json_only, _run

router = APIRouter()


@router.get("/api/filing-suggestions")
async def list_suggestions(project: str | None = None, p: Principal = require("read"), repo=Depends(get_repo),
                           now: int = Depends(get_now)):
    return await autofile.suggestions(repo, now=now, project_key=project)


def _view(row: dict) -> dict:
    return {**row, "reasons": json.loads(row["reasons"]), "sure": bool(row["sure"])}


ACTIONS = {"accept": autofile.accept, "dismiss": autofile.dismiss, "undo": autofile.undo}


async def _act(action, suggestion_id, request, p, repo, now):
    _json_only(request)
    return _view(await _run(ACTIONS[action](repo, suggestion_id=suggestion_id, actor=p.name, now=now)))


@router.post("/api/filing-suggestions/{suggestion_id}/accept")
async def accept(suggestion_id: int, request: Request, p: Principal = require("write"), repo=Depends(get_repo),
                 now: int = Depends(get_now)):
    return await _act("accept", suggestion_id, request, p, repo, now)


@router.post("/api/filing-suggestions/{suggestion_id}/dismiss")
async def dismiss(suggestion_id: int, request: Request, p: Principal = require("write"), repo=Depends(get_repo),
                  now: int = Depends(get_now)):
    return await _act("dismiss", suggestion_id, request, p, repo, now)


@router.post("/api/filing-suggestions/{suggestion_id}/undo")
async def undo(suggestion_id: int, request: Request, p: Principal = require("write"), repo=Depends(get_repo),
               now: int = Depends(get_now)):
    return await _act("undo", suggestion_id, request, p, repo, now)
