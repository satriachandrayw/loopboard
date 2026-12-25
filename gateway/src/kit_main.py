"""The gateway with the kit's test address, for a local run only (scripts/acceptance-gateway.sh). main.py never imports it."""
import json
import time

from workers import Response

import main
from kit_hooks import answer, skew
from loopboard_gateway import admin
from loopboard_gateway.db import Repo
from loopboard_gateway.http import handle
from loopboard_gateway.pass_on import clean, every_minute, pass_on


class FromBoard(main.FromBoard):
    pass


class Default(main.Default):
    async def fetch(self, request):
        repo = Repo(self.env.DB)
        ahead = await skew(repo)

        def clock():
            return int(time.time() * 1000) + ahead

        path = "/" + request.url.split("://", 1)[-1].partition("/")[2].partition("?")[0]
        repo.written, waits, headers = 0, None, {}
        board = getattr(self.env, "BOARD", None)
        if path == "/kit/minute":
            said = await every_minute(repo, board, clock=clock)
            status, body = 200, {s: str(x) for s, x in said.items()}
        elif path == "/kit/overview":
            status, body = 200, await admin.overview(repo)
        elif path == "/kit/pass_on":
            n = await pass_on(repo, board, json.loads(await request.bytes())["source"], clock=clock, seconds=60)
            status, body = 200, {"passed_on": n}
        elif path == "/kit/clean":
            status, body = 200, {"removed": await clean(repo, clock())}
        elif path.startswith("/kit/"):
            status, body = await answer(repo, path.removeprefix("/kit/"), await request.bytes(), clock())
        else:
            status, body, headers, waits = await handle(repo, request.method, path, request.headers, request.bytes, now=clock())
        later = request.headers.get("x-kit-later")  # the measurement passes on in a run of its own
        if waits is not None and not later:
            self.ctx.waitUntil(main.pass_on_now(Repo(self.env.DB), board, waits, clock))
        return Response(json.dumps(body, ensure_ascii=False), status=status, headers={
            "Content-Type": "application/json", "X-Rows-Written": str(repo.written), **headers})
