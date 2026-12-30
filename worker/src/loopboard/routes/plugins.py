"""The two routes of a plugin (docs/plugins.md): its script sends a report, its page reads the newest one. A plugin that is
off is not there: 404, and nothing of it is read or stored."""
from fastapi import APIRouter, Depends, HTTPException, Request

from loopboard.app import get_now, get_plugins, get_repo
from loopboard.auth import Principal, signed_in
from loopboard.plugins import MAX_BYTES, PLUGINS, Plugin, scope
from loopboard.plugins.base import Refused, newest, read, store

router = APIRouter()


def _on(request: Request, plugin_id: str) -> Plugin:
    if plugin_id not in get_plugins(request):
        raise HTTPException(404, "no such plugin, or it is switched off")
    return PLUGINS[plugin_id]


async def _body(request: Request) -> bytes:
    """The body, read no further than the limit."""
    out = bytearray()
    async for chunk in request.stream():
        out += chunk
        if len(out) > MAX_BYTES:
            raise HTTPException(413, f"a report is at most {MAX_BYTES} bytes")
    return bytes(out)


@router.post("/api/ingest/plugins/{plugin_id}")
async def send(plugin_id: str, request: Request, p: Principal = Depends(signed_in), repo=Depends(get_repo), now: int = Depends(get_now)):
    plugin = _on(request, plugin_id)
    if p.scopes != {scope(plugin_id)}:  # that right and no other, so this key can send this report and nothing else
        raise HTTPException(403, "forbidden")
    try:
        made_at, report = read(plugin, await _body(request), now=now)
    except Refused as e:
        raise HTTPException(422, str(e)) from None
    return {"stored": await store(repo, plugin, made_at=made_at, report=report, now=now)}


@router.get("/api/plugins/{plugin_id}")
async def show(plugin_id: str, request: Request, p: Principal = Depends(signed_in), repo=Depends(get_repo)):
    plugin = _on(request, plugin_id)
    if "read" not in p.scopes:
        raise HTTPException(403, "forbidden")
    return await newest(repo, plugin)
