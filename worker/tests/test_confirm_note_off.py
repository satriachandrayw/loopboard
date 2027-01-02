"""A note on a task waiting for the owner's Confirm done (GitHub issue #36) ships behind both switches: with
NUDGE_ENABLED or BUMP_AGENTS off, the task's messages read, the note's POST, the task read, the board and Needs you
answer byte for byte as on `main` before it.

`data/confirm_note_off_golden.json` was recorded by running this same file on `main` (LOOPBOARD_WRITE_GOLDEN=1); the
scenario uses only what `main` already had, so the file proves the switched-off responses did not move.
Updated since, for these fields only: `proof` on a task waiting for Confirm done (GitHub issue #105); `design_or_plan` in the
evidence, and `format_notes` split from `format_missing` (GitHub issue #107); the `waiting` column of the tasks board (#134).
"""
import json
import os
from pathlib import Path

from tests.screen import as_before
from tests.test_auth import access_app
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_runner_queue import key_of, owner

GOLDEN = Path(__file__).resolve().parent / "data" / "confirm_note_off_golden.json"
NOTE = "The empty state is still missing."
AGENTS = {"builder": "hermes", "planner": "paperclip"}
SWITCHES = ((None, None), (True, None), (None, AGENTS))  # (nudge, bump): every combination with one of them off


async def seed(repo):
    """Tasks an agent marked done that wait for the owner's confirm, one per way a note could (not) reach the agent."""
    e = await mk_epic(repo)
    tasks = {}
    # no agent record, its agent has a runner
    tasks["unlinked"] = await mk_task(repo, epic_id=e, summary="Fix the copy", status="done", waiting_on="agent:builder")
    # its Kanban card (linked, not its origin) was canceled, so no live link: still waits for the confirm
    tasks["card"] = await mk_task(repo, epic_id=e, summary="Card work", status="done", waiting_on="agent:builder")
    await mk_item(repo, "t_9", epic_id=e, source="kanban", cat="canceled", task_id=tasks["card"])
    # its agent works in Paperclip, and one no runner knows
    tasks["paper"] = await mk_task(repo, epic_id=e, summary="Paper work", status="done", waiting_on="agent:planner")
    tasks["ghost"] = await mk_task(repo, epic_id=e, summary="Ghost work", status="done", waiting_on="agent:ghostbot")
    # waits on the owner, no agent named
    tasks["human"] = await mk_task(repo, epic_id=e, summary="Mine", status="done", waiting_on="human:owner")
    # confirmed already: nothing to confirm
    tasks["confirmed"] = await mk_task(repo, epic_id=e, summary="Old work", status="done", waiting_on="agent:builder",
                                       confirmed=5)
    return {name: await key_of(repo, t) for name, t in tasks.items()}


async def reads(c, keys, h) -> dict:
    got = {}
    for name, key in keys.items():
        got[f"GET messages {name}"] = (await c.get(f"/api/tasks/{key}/messages", headers=h)).json()
        got[f"GET task {name}"] = (await c.get(f"/api/tasks/{key}", headers=h)).json()
    got["needs-you"] = (await c.get("/api/needs-you", headers=h)).json()
    got["board"] = (await c.get("/api/projects/DEMO/tasks", headers=h)).json()
    return got


async def switched_off(make_app, client_for) -> dict:
    out = {}
    for nudge, bump in SWITCHES:
        app, repo = access_app(lambda **kw: make_app(nudge_enabled=nudge, bump_agents=bump, **kw))
        keys = await seed(repo)
        got = {}
        async with client_for(app) as c:
            got["health"] = (await c.get("/api/health", headers=owner())).json()
            got["before"] = await reads(c, keys, owner())
            for name, key in keys.items():
                r = await c.post(f"/api/tasks/{key}/messages", json={"kind": "comment", "text": NOTE}, headers=owner())
                got[f"POST comment {name}"] = [r.status_code, r.json()]
            got["after"] = await reads(c, keys, owner())
        out[f"nudge={nudge} bump={bool(bump)}"] = got
    return out


async def test_switched_off_responses_match_main(make_app, client_for):
    got = await switched_off(make_app, client_for)
    if os.environ.get("LOOPBOARD_WRITE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=False) + "\n")
    # A Needs you task row's `card` came later (design F, tests/test_card_facts.py) and has nothing to do with the note.
    for run in got.values():
        for r in run["before"]["needs-you"] + run["after"]["needs-you"]:
            assert ("card" in r) == (r["kind"] == "task")
            r.pop("card", None)
    # byte for byte, key order included
    assert json.dumps(as_before(got), indent=1) + "\n" == GOLDEN.read_text()
