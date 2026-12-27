"""The bump box (GitHub issue #30) ships switched off: with the Worker var BUMP_AGENTS absent, the task's messages read,
the POST refusals, the runner's pull and /api/health answer byte for byte as on `main` before the bump.

`data/bump_off_golden.json` was recorded by running this same file on `main` (LOOPBOARD_WRITE_GOLDEN=1); the scenario
uses only what `main` already had, so the file proves the switched-off responses did not move.
"""
import json
import os
from pathlib import Path

from tests.test_auth import access_app, add_token, bearer
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_runner_queue import key_of, owner
from tests.screen import as_before

GOLDEN = Path(__file__).resolve().parent / "data" / "bump_off_golden.json"
NOTE = "Carry on with this task."


async def seed(repo):
    """One task of each kind the bump is about, plus a linked one and one waiting on the owner."""
    e = await mk_epic(repo)
    tasks = {}
    # an agent's task with no link at all, stalled
    tasks["unlinked"] = await mk_task(repo, epic_id=e, summary="Fix the copy", waiting_on="agent:builder")
    await repo.execute("update tasks set stalled_since = 5, goal = 'Short copy.' where id = ?", (tasks["unlinked"],))
    await repo.execute("insert into doc_links(subject_type, subject_id, kind, ref, title, role, added_by, added_at) "
                       "values ('task', ?, 'note', 'designs/copy.md', 'Copy', 'design', 'tester', 1)",
                       (tasks["unlinked"],))
    # a GitHub issue waiting on an agent no runner knows
    tasks["issue"] = await mk_task(repo, epic_id=e, summary="Triage it", waiting_on="agent:ghostbot")
    i = await mk_item(repo, "acme/app#9", epic_id=e, source="github-issues", task_id=tasks["issue"],
                      cat="backlog", waiting_on="agent:ghostbot")
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, tasks["issue"]))
    # a Paperclip issue (tracked only)
    tasks["paper"] = await mk_task(repo, epic_id=e, summary="Paper work", waiting_on="agent:planner")
    p = await mk_item(repo, "ACME-3", epic_id=e, source="paperclip", task_id=tasks["paper"], waiting_on="agent:planner")
    await repo.execute("update items set url = 'https://paper.example/ACME-3', raw_status = 'in_progress' where id = ?",
                       (p,))
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (p, tasks["paper"]))
    # a Kanban card's task with a nudge already sent
    tasks["card"] = await mk_task(repo, epic_id=e, summary="Card work", waiting_on="agent:builder")
    k = await mk_item(repo, "t_9", epic_id=e, source="kanban", task_id=tasks["card"])
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (k, tasks["card"]))
    await repo.execute("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) "
                       "values ('hermes', 'comment', ?, 'kanban:t_9', 'Earlier note', 'human:o', 10)", (tasks["card"],))
    # waiting on the owner, no link
    tasks["human"] = await mk_task(repo, epic_id=e, summary="Mine", waiting_on="human:owner")
    return {name: await key_of(repo, t) for name, t in tasks.items()}


async def switched_off(make_app, client_for) -> dict:
    out = {}
    for nudge in (None, True):
        app, repo = access_app(lambda **kw: make_app(nudge_enabled=nudge, **kw))
        keys = await seed(repo)
        human = await add_token(repo, name="me", scopes="read,write,human")
        runner = await add_token(repo, name="hermes-runner", scopes="runner:hermes")
        got = {}
        async with client_for(app) as c:
            for who, h in (("owner", owner()), ("token", bearer(human))):
                got[f"health {who}"] = (await c.get("/api/health", headers=h)).json()
            for name, key in keys.items():
                got[f"GET {name}"] = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
            for name, key in keys.items():
                r = await c.post(f"/api/tasks/{key}/messages", json={"kind": "comment", "text": NOTE}, headers=owner())
                got[f"POST comment {name}"] = [r.status_code, r.json()]
            for kind in ("send_back", "validate", "cancel"):
                body = {"kind": kind, "text": "Redo it"}
                r = await c.post(f"/api/tasks/{keys['unlinked']}/messages", json=body, headers=owner())
                got[f"POST {kind} unlinked"] = [r.status_code, r.json()]
            got["pull hermes"] = (await c.get("/api/runners/hermes/messages", headers=bearer(runner))).json()
            for name, key in keys.items():
                got[f"GET after {name}"] = (await c.get(f"/api/tasks/{key}/messages", headers=owner())).json()
        out[f"nudge={nudge}"] = got
    return out


async def test_switched_off_responses_match_main(make_app, client_for):
    got = await switched_off(make_app, client_for)
    if os.environ.get("LOOPBOARD_WRITE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=False) + "\n")
    # byte for byte, key order included
    assert json.dumps(as_before(got), indent=1) + "\n" == GOLDEN.read_text()
