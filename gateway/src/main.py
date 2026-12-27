import json
import time

from workers import Response, WorkerEntrypoint

from loopboard_gateway import admin, commands
from loopboard_gateway.db import Repo
from loopboard_gateway.http import handle
from loopboard_gateway.pass_on import BoardDown, every_minute, pass_on, tell
from loopboard_gateway.source import Refused

AT_ONCE_SECONDS = 20  # work after the answer may take 30 seconds at most


def clock() -> int:
    return int(time.time() * 1000)


def say(**what) -> None:
    print(json.dumps(what))


async def pass_on_now(repo, board, source: str, clock=clock) -> None:
    """Right after a message or a report was stored. Whatever stops this, the minute check goes on with it."""
    if board is None:
        return
    for at, work in (("pass_on", lambda: pass_on(repo, board, source, clock=clock, seconds=AT_ONCE_SECONDS)), ("tell", lambda: tell(repo, board, source))):
        try:
            await work()
        except BoardDown as e:
            say(level="warn", at=at, source=source, board="down", why=str(e))
        except Exception as e:  # noqa: BLE001
            say(level="error", at=at, source=source, error=f"{type(e).__name__}: {e}"[:500])


class Default(WorkerEntrypoint):
    """The address connectors use. It has no page and no path without a key."""

    clock = staticmethod(clock)

    async def _slow_down(self, source: str) -> bool:
        limit = getattr(self.env, "LIMIT", None)
        if limit is None:
            return False
        return not (await limit.limit({"key": source})).success

    async def fetch(self, request):
        path = "/" + request.url.split("://", 1)[-1].partition("/")[2].partition("?")[0]
        repo = Repo(self.env.DB)
        status, body, headers, waits = await handle(
            repo, request.method, path, request.headers, request.bytes, now=self.clock(), slow_down=self._slow_down)
        if waits is not None:
            self.ctx.waitUntil(pass_on_now(repo, getattr(self.env, "BOARD", None), waits, self.clock))
        return Response(json.dumps(body, ensure_ascii=False), status=status, headers={
            "Content-Type": "application/json", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **headers})

    async def scheduled(self, controller=None, env=None, ctx=None):
        said = await every_minute(Repo(self.env.DB), getattr(self.env, "BOARD", None), clock=self.clock)
        for source, what in said.items():
            if isinstance(what, BaseException):
                say(level="warn" if isinstance(what, BoardDown) else "error", at="minute", source=source, why=f"{type(what).__name__}: {what}"[:500])


class FromBoard(WorkerEntrypoint):
    """What the board may ask, over its own binding; it has no address. Every answer is `{"status", "body"}` as text."""

    clock = staticmethod(clock)

    async def _answer(self, work) -> str:
        try:
            return json.dumps({"status": 200, "body": await work})
        except Refused as e:
            return json.dumps({"status": e.status, "body": e.body})

    async def overview(self) -> str:
        return await self._answer(admin.overview(Repo(self.env.DB)))

    async def switches(self) -> str:
        return await self._answer(admin.switches(Repo(self.env.DB)))

    async def dismiss(self, source: str, mid: str, who: str) -> str:
        return await self._answer(admin.dismiss(Repo(self.env.DB), source, mid, who=who, now=self.clock()))

    async def try_again(self, source: str, mid: str, who: str) -> str:
        repo = Repo(self.env.DB)

        async def work():
            state = await admin.try_again(repo, source, mid, who=who, now=self.clock())
            if state == "waiting":
                await pass_on_now(repo, getattr(self.env, "BOARD", None), source, self.clock)
            return await admin.state_of(repo, source, mid)
        return await self._answer(work())

    async def held(self, source: str, code: str, action: str, who: str) -> str:
        repo = Repo(self.env.DB)

        async def work():
            out = await admin.held(repo, source, code, action, who=who, now=self.clock())
            await pass_on_now(repo, getattr(self.env, "BOARD", None), source, self.clock)
            return out
        return await self._answer(work())

    async def give(self, source: str, command: str) -> str:
        return await self._answer(commands.give(Repo(self.env.DB), source, json.loads(command), self.clock()))
