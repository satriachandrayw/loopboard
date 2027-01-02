from fastapi import APIRouter, Depends, HTTPException

from loopboard import contexts, not_live, source_runs, switches
from loopboard.app import get_now, get_repo
from loopboard.auth import Principal, require
from loopboard.ingest import ingest_items
from loopboard.model import IngestIn, ValidationError

router = APIRouter()


@router.post("/api/ingest")
async def ingest(body: IngestIn, p: Principal = require("ingest"),
                 repo=Depends(get_repo), now: int = Depends(get_now)):
    if p.kind == "token" and p.source is None:
        raise HTTPException(403, "connector tokens must be bound to a source")
    if p.source is not None and p.source != body.source:
        raise HTTPException(403, "token is bound to another source")
    try:
        # Project contexts (issue #42) are checked before anything is written and stored after the items; a
        # request without them answers exactly as before.
        projects = await contexts.resolve(repo, body.contexts) if body.contexts else {}
        homes = await switches.resolve(repo, body.switches) if body.switches else {}
        out = await ingest_items(repo, source=body.source, items=body.items,
                                 actor=p.name, via="ingest", now=now, still_open=body.still_open)
    except ValidationError as e:
        raise HTTPException(422, str(e)) from None
    if body.contexts:
        out["contexts"] = await contexts.store(repo, source=body.source, contexts=body.contexts,
                                               projects=projects, now=now)
    if body.switches:
        out["switches"] = await switches.store(repo, source=body.source, sent=body.switches, projects=homes, now=now)
    if not body.contexts and not body.switches and not body.items and body.still_open is None:  # a connector that lost its place asks how far it got (#92)
        out["last_good_at"] = await source_runs.last_good(repo, body.source)
        out["not_live"] = await not_live.held(repo, body.source)  # what it must read again, however old (#119)
    return out


@router.post("/api/ingest/messages")
async def message(body: source_runs.MessageIn, p: Principal = require("ingest"),
                  repo=Depends(get_repo), now: int = Depends(get_now)):
    """One message of the connector contract (docs/contract.md). Which source it is about comes from the key alone."""
    if p.source is None:
        raise HTTPException(403, "only a connector token bound to a source may send this")
    await source_runs.store(repo, source=p.source, run=body.run, now=now)
    return {"accepted": True}
