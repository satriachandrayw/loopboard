import time

from workers import asgi

from loopboard import autofile, cron
from loopboard.app import build_app
from loopboard.db import Repo

app = build_app()


class Default(asgi.entrypoint(app)):
    # The SDK dispatches the JS handler `scheduled(controller)`; `self.env` carries the
    # bindings. `env`/`ctx` are accepted too in case a caller passes them.
    async def scheduled(self, controller=None, env=None, ctx=None):
        env = env if env is not None else self.env
        repo = Repo(env.DB)
        await cron.run_stall_transitions(repo, now=int(time.time()))
        # Off unless AUTO_FILING is `suggest` or `auto` (docs/design-auto-filing.md).
        await autofile.run(repo, now=int(time.time()), mode=getattr(env, "AUTO_FILING", "") or "")
