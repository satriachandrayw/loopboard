from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from loopboard import card_answers, contexts, not_live, reads, source_answers, source_runs, switches
from loopboard.app import get_answer_enabled, get_evidence_since, get_format_since, get_now, get_paperclip_answers, get_repo
from loopboard.auth import Principal, require
from loopboard.routes import gateway

router = APIRouter()
Group = Literal["agent", "human", "source"]
Stage = Literal["backlog", "ready", "in_progress", "review"]
Fixer = Literal["agent", "human"]
Changes = Literal["default", "all"]  # the task page's activity: sync changes folded, or all
Since = Depends(get_evidence_since)
FSince = Depends(get_format_since)
FormatKind = Literal["task", "epic", "pr"]


@router.get("/api/projects")
async def projects(p: Principal = require("read"), repo=Depends(get_repo)):
    return await reads.projects(repo)


@router.get("/api/sources")
async def sources(request: Request, p: Principal = require("read"), repo=Depends(get_repo), now: int = Depends(get_now)):
    return {"sources": await source_runs.listing(repo, now=now, ask=lambda: gateway.switches(request))}


@router.get("/api/board")
async def board(project: str | None = None, waiting_on: Group | None = None,
                p: Principal = require("read"), repo=Depends(get_repo), now: int = Depends(get_now),
                fsince: int | None = FSince):
    return await reads.board(repo, now=now, project_key=project, waiting_on=waiting_on, fsince=fsince)


@router.get("/api/needs-you")
async def needs_you(request: Request, project: str | None = None, limit: int | None = Query(None, ge=1, le=100),
                    offset: int = Query(0, ge=0), sort: Literal["asc", "desc"] = "asc",
                    p: Principal = require("read"), repo=Depends(get_repo), now: int = Depends(get_now)):
    if limit is None:
        out = rows = await reads.needs_you(repo, now=now, project_key=project, sort=sort)
    else:
        out = await reads.needs_you_page(repo, now=now, project_key=project, limit=limit, offset=offset, sort=sort)
        rows = out["rows"]
    await card_answers.attach(repo, [r.get("decision") for r in rows], get_paperclip_answers(request))
    await source_answers.attach(repo, [r.get("decision") for r in rows], get_answer_enabled(request))
    return out


@router.get("/api/not-live")
async def not_live_yet(project: str | None = None, rows: bool = True, p: Principal = require("read"), repo=Depends(get_repo),
                       now: int = Depends(get_now)):
    out = await not_live.view(repo, project_key=project, with_rows=rows)
    if out is None:
        raise HTTPException(404, f"project {project} not found")
    await switches.attach(repo, out, project_key=project, with_rows=rows, now=now)
    return out


@router.get("/api/stalled")
async def stalled(waiting_on: Group | None = None, project: str | None = None, p: Principal = require("read"),
                  repo=Depends(get_repo), now: int = Depends(get_now)):
    return await reads.stalled(repo, now=now, waiting_on=waiting_on, project_key=project)


@router.get("/api/unfiled")
async def unfiled(project: str | None = None, state: Literal["open", "all"] = "open",
                  p: Principal = require("read"), repo=Depends(get_repo), now: int = Depends(get_now),
                  fsince: int | None = FSince):
    return await reads.unfiled(repo, now=now, project_key=project, state=state, fsince=fsince)


@router.get("/api/epics/{key}")
async def epic_detail(key: str, p: Principal = require("read"), repo=Depends(get_repo),
                      now: int = Depends(get_now), since: int | None = Since, fsince: int | None = FSince):
    out = await reads.epic_detail(repo, key=key, now=now, since=since, fsince=fsince)
    if out is None:
        raise HTTPException(404, f"epic {key} not found")
    return out


@router.get("/api/projects/{project_key}/tasks")
async def tasks_board(project_key: str, p: Principal = require("read"), repo=Depends(get_repo),
                      now: int = Depends(get_now), since: int | None = Since, fsince: int | None = FSince):
    out = await reads.tasks_board(repo, project_key=project_key, now=now, since=since, fsince=fsince)
    if out is None:
        raise HTTPException(404, f"project {project_key} not found")
    return out


@router.get("/api/projects/{project_key}/status")
async def project_status(project_key: str, p: Principal = require("read"), repo=Depends(get_repo),
                         now: int = Depends(get_now)):
    out = await reads.project_status(repo, project_key=project_key, now=now)
    if out is None:
        raise HTTPException(404, f"project {project_key} not found")
    return out


@router.get("/api/projects/{project_key}/epics")
async def project_epics(project_key: str, p: Principal = require("read"), repo=Depends(get_repo),
                        now: int = Depends(get_now)):
    out = await reads.project_epics(repo, project_key=project_key, now=now)
    if out is None:
        raise HTTPException(404, f"project {project_key} not found")
    return out


@router.get("/api/projects/{project_key}/context")
async def project_context(project_key: str, p: Principal = require("read"), repo=Depends(get_repo)):
    out = await contexts.project_context(repo, project_key=project_key)
    if out is None:
        raise HTTPException(404, f"project {project_key} not found")
    return out


@router.get("/api/tasks/{key}")
async def task_detail(key: str, request: Request, activity_limit: int = Query(10, ge=1, le=50),
                      activity_offset: int = Query(0, ge=0), changes: Changes = "default",
                      p: Principal = require("read"), repo=Depends(get_repo), now: int = Depends(get_now),
                      since: int | None = Since, fsince: int | None = FSince):
    out = await reads.task_detail(repo, key=key, now=now, activity_limit=activity_limit,
                                  activity_offset=activity_offset, since=since, fsince=fsince, changes=changes)
    if out is None:
        raise HTTPException(404, f"task {key} not found")
    # The computed `ask` and the list may hold the same question as two views.
    for views in ([(out.get("ask") or {}).get("decision")], [a.get("decision") for a in out.get("open_asks", ())]):
        await source_answers.attach(repo, views, get_answer_enabled(request))
    await card_answers.attach(repo, [a.get("decision") for a in (out.get("ask") or {}, *out.get("open_asks", ()))],
                              get_paperclip_answers(request))
    return out


@router.get("/api/evidence")
async def evidence(project: str | None = None, stage: Stage | None = None, fixer: Fixer | None = None,
                   p: Principal = require("read"), repo=Depends(get_repo), now: int = Depends(get_now),
                   since: int | None = Since):
    return await reads.evidence(repo, now=now, since=since, project_key=project, stage=stage, fixer=fixer)


@router.get("/api/format")
async def format_gaps(project: str | None = None, kind: FormatKind | None = None, notes: bool = False, p: Principal = require("read"),
                      repo=Depends(get_repo), now: int = Depends(get_now), fsince: int | None = FSince):
    return await reads.format_gaps(repo, now=now, fsince=fsince, project_key=project, kind=kind, notes=notes)
