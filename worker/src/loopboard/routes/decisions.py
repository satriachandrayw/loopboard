import json

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from loopboard import reads
from loopboard.app import get_now, get_repo
from loopboard.auth import Principal, require
from loopboard.decisions import DECISION_STATUSES
from loopboard.model import EPIC_KEY, TASK_KEY

router = APIRouter()
STATUS_FILTERS = (*reads.STATUS_GROUPS, *DECISION_STATUSES)


class DecisionLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    task_key: str | None = Field(default=None, pattern=f"{TASK_KEY}|{EPIC_KEY}")


@router.get("/api/decisions")
async def mirror(since: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=200), offset: int = Query(0, ge=0),
                 unsorted: str | None = None, p: Principal = require("read"), repo=Depends(get_repo)):
    if unsorted == "1":
        return await reads.decisions_unsorted(repo, limit=limit, offset=offset)
    rows, cursor = await reads.decision_mirror(repo, since=since, limit=limit)
    return {"decisions": rows, "cursor": cursor}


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
        ])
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
