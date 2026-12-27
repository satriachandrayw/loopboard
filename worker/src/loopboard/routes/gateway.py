"""The Sources page's part about the gateway: records set aside, a held listing, and what to do with them. The paths start with
/api/ingest, which connectors and agents reach with a token. Without a gateway they say so and do nothing."""
import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from loopboard import source_runs
from loopboard.app import get_repo
from loopboard.auth import Principal, require

router = APIRouter()
READ_SECONDS, ACT_SECONDS = 8, 30
SWITCH_SECONDS = 2  # asked with every read of the sources, which must not wait long for it


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=200)


class HeldIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    action: Literal["close", "keep"]


def binding(request: Request):
    override = getattr(request.app.state, "gateway", None)
    return override if override is not None else getattr(request.scope.get("env"), "GATEWAY", None)


async def _ask(request: Request, name: str, *args, seconds: int):
    """(status, body) from the gateway; 503 when it does not answer."""
    try:
        got = json.loads(await asyncio.wait_for(getattr(binding(request), name)(*args), seconds))
        return got["status"], got["body"]
    except Exception as e:  # noqa: BLE001 - the binding raises its own types
        print(json.dumps({"level": "warn", "at": "gateway", "call": name, "error": f"{type(e).__name__}: {e}"[:300]}))
        return 503, {"error": "no_answer", "detail": "the gateway does not answer"}


async def _act(request: Request, name: str, *args):
    if binding(request) is None:
        raise HTTPException(404, "there is no gateway")
    status, body = await _ask(request, name, *args, seconds=ACT_SECONDS)
    if status != 200:
        raise HTTPException(status, body["detail"])
    return body


async def switches(request: Request) -> dict[str, bool] | None:
    """Which sources are switched on at the gateway, or None without an answer."""
    if binding(request) is None:
        return None
    status, body = await _ask(request, "switches", seconds=SWITCH_SECONDS)
    return body["sources"] if status == 200 else None


@router.get("/api/ingest/gateway")
async def overview(request: Request, p: Principal = require("read"), repo=Depends(get_repo)):
    if binding(request) is None:
        return {"connected": False, "sources": []}
    status, body = await _ask(request, "overview", seconds=READ_SECONDS)
    sources = body["sources"] if status == 200 else []
    aside = {s["name"]: [a["record"] for a in s.get("set_aside", ()) if a.get("record")] for s in sources}
    pages = await source_runs.pages_of(repo, aside)
    for s in sources:
        for a in s.get("set_aside", ()):
            if url := pages.get((s["name"], a.get("record"))):
                a["url"] = url
    return {"connected": True, "answers": status == 200, "sources": sources}


@router.post("/api/ingest/gateway/{source}/retry")
async def retry(source: str, body: MessageIn, request: Request, p: Principal = require("write")):
    return await _act(request, "try_again", source, body.id, p.name)


@router.post("/api/ingest/gateway/{source}/dismiss")
async def dismiss(source: str, body: MessageIn, request: Request, p: Principal = require("write")):
    return await _act(request, "dismiss", source, body.id, p.name)


@router.post("/api/ingest/gateway/{source}/held")
async def held(source: str, body: HeldIn, request: Request, p: Principal = require("write")):
    return await _act(request, "held", source, body.code, body.action, p.name)
