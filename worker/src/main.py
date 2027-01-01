import json
import time

from workers import WorkerEntrypoint, asgi

from loopboard import ask_tasks, autofile, card_answers, closed_waits, cron, filing_format, gateway, merged_questions, named_issues, question_links, questions, record_links, record_waits, source_answers, task_fill, worktype
from loopboard.app import build_app, clef
from loopboard.db import Repo

app = build_app()


class Default(asgi.entrypoint(app)):
    # The SDK dispatches the JS handler `scheduled(controller)`; `self.env` carries the
    # bindings. `env`/`ctx` are accepted too in case a caller passes them.
    async def scheduled(self, controller=None, env=None, ctx=None):
        env = env if env is not None else self.env
        repo = Repo(env.DB)
        # Open questions on a merged-away task go to the one it was merged into (loopboard#106).
        await merged_questions.settle(repo, now=int(time.time()))
        # Questions that name work the board knows by now (loopboard#108).
        await question_links.settle(repo, now=int(time.time()))
        # Tasks that wait on the owner because of a closed record alone (loopboard#104).
        await closed_waits.settle(repo, now=int(time.time()))
        # Questions whose own task still shows words its source has changed since (loopboard#121).
        await ask_tasks.settle(repo, now=int(time.time()))
        await cron.run_stall_transitions(repo, now=int(time.time()))
        # An answer to a question card that waited over a day: not sent, and its question is open again (loopboard#73).
        await card_answers.expire(repo, now=int(time.time()))
        # His answer to a question in words that did not arrive: the question is open again (loopboard#130).
        await questions.settle(repo, now=int(time.time()))
        # Gateway records that name a task, epic or project the board has by now.
        await record_waits.retry(repo, now=int(time.time()))
        # What gateway records say they belong to, for what came or was filed since (docs/gateway.md).
        await record_links.settle(repo, actor="cron", via="cron", now=int(time.time()))
        # Tasks that still miss a part another of their records has (docs/design-source-text.md).
        await task_fill.run(repo, actor="cron", via="cron", now=int(time.time()))
        # Off unless AUTO_FILING is `suggest` or `auto` (docs/design-auto-filing.md).
        await autofile.run(repo, now=int(time.time()), mode=getattr(env, "AUTO_FILING", "") or "")
        # A pull request and the issue its title names, each on a task of its own (loopboard#110). Under the same switch.
        await named_issues.settle(repo, now=int(time.time()), mode=getattr(env, "AUTO_FILING", "") or "")
        # Change types (docs/design-filing-format.md): the label and commit-prefix rules every run; the AI
        # pass only when WORK_TYPE_AI is `on` and the Workers AI binding `AI` is configured.
        await worktype.run(repo, now=int(time.time()), ai=clef_caller(env))
        await filing_format.run(repo, now=int(time.time()))


class FromGateway(WorkerEntrypoint):
    """What the gateway may ask, over its own binding (docs/gateway.md). It has no address."""

    async def take_in(self, text: str) -> str:
        return json.dumps(await gateway.take_in(Repo(self.env.DB), json.loads(text), now=int(time.time())))

    async def outcomes(self, text: str) -> str:
        return json.dumps(await source_answers.take_outcomes(Repo(self.env.DB), json.loads(text), now=int(time.time())))

    async def probe(self) -> str:
        return await gateway.probe(Repo(self.env.DB), now=int(time.time()))


def clef_caller(env):
    """An async callable that sends a Clef body to Workers AI and returns the reply as Python data, or None
    when the AI pass is off (WORK_TYPE_AI is not `on`, or no `AI` binding)."""
    if (getattr(env, "WORK_TYPE_AI", "") or "") != "on":
        return None
    return clef(getattr(env, "AI", None), worktype.MODEL_ID)
