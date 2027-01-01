"""A source that moved to the gateway reads as it did before. Each of today's eight sources sends the same things both ways, to
a board of its own; what the board then answers is kept in web/src/test/moved.json, and web/src/moved.test.tsx draws both and
compares every word. After a change on purpose: MOVED_WRITE=1 uv run --python 3.13 pytest -q tests/test_moved_words.py"""
import json
import os
from pathlib import Path

import pytest

from loopboard import gateway, kinds
from loopboard.gateway import _iso
from loopboard.ingest import ingest_items
from loopboard.model import ItemIn
from loopboard.reads import decision_views, load_tasks
from tests.test_auth import NOW, access_app, add_token, bearer
from tests.test_runner_queue import owner

FILE = Path(__file__).resolve().parents[2] / "web" / "src" / "test" / "moved.json"
AT = _iso(NOW - 3600)
PAPER, PR, ISSUE = "https://paperclip.example.test/issues/OPS-12", "https://github.com/acme/app/pull/7", "https://github.com/acme/app/issues/9"
CARD = "0a1b2c3d-0000-4000-8000-000000000001"
V = "0123456789abcdef"
LINE = {"at": AT, "by": "pinot", "kind": "comment", "text": "Half of the pages are done"}
PICK = [{"id": "x", "label": "Friday"}, {"id": "y", "label": "Monday", "note": "After the holiday."}]
Q = {"id": "q1", "prompt": "Which day do we send it?", "required": True, "mode": "single", "other": True}


def today(rid, **more):
    return {"external_id": rid, "last_activity_at": AT, "project_key": "DEMO", "own_task": True, **more}


def moved(rid, kind, **more):
    return {"id": rid, "version": 1, "kind": kind, "fingerprint": "f", "last_activity_at": AT, "project": "DEMO", "own_task": True, **more}


# Each source's records as today's connector sends them, and as the contract has them.
BOTH = {
    "orca": ([today("pinot#7/w1", title="Copy the pages", status_category="in_progress", raw_status="working", owner="agent:pinot", waiting_on="agent:pinot",
                    beat_at=AT, beat_note="Copying", own_task=None),
              today("pinot#7", title="Move the pages", status_category="in_progress", raw_status="in_progress", owner="agent:pinot", waiting_on="agent:pinot",
                    next_step="Copy the last pages", progress=[{"ref": "c1", **LINE}], claims=["orca:pinot#7/w1"]),
              today("pinot#8", title="Pick a color", status_category="blocked", raw_status="needs_you", owner="agent:pinot", waiting_on="human:sam",
                    blocked_reason="needs_input", next_step="Blue or red?")],
             [moved("7/w1", "run", shown_as="pinot#7/w1", title="Copy the pages", state="in_progress", source_state="working", owner="agent:pinot", waits_on="agent:pinot",
                    sign_of_life={"at": AT, "note": "Copying"}, addresses=["run:w1", "orca:pinot#7/w1"], own_task=False),
              moved("7", "work", shown_as="pinot#7", title="Move the pages", state="in_progress", source_state="in_progress", owner="agent:pinot", waits_on="agent:pinot",
                    next_step="Copy the last pages", progress=[{"id": "c1", **LINE}], addresses=["orca:pinot#7"],
                    links=[{"type": "worked_by", "to": "run:w1"}]),
              moved("8", "work", shown_as="pinot#8", title="Pick a color", state="blocked", source_state="needs_you", owner="agent:pinot", waits_on="human:sam",
                    blocked_reason="needs_input", next_step="Blue or red?", addresses=["orca:pinot#8"])]),
    "kanban": ([today("t_1a2b3c", title="Clean the list", status_category="blocked", raw_status="blocked", owner="agent:maker", waiting_on="human:sam",
                      blocked_reason="needs_input", beat_at=AT)],
               [moved("t_1a2b3c", "work", title="Clean the list", state="blocked", source_state="blocked", owner="agent:maker", waits_on="human:sam",
                      blocked_reason="needs_input", sign_of_life={"at": AT})]),
    "github": ([today("acme/app#7", title="Fix the upload", url=PR, status_category="review", raw_status="open", owner="agent:coder", waiting_on="human:sam", branch="fix")],
               [moved("acme/app#7", "change", title="Fix the upload", url=PR, state="review", source_state="open", owner="agent:coder", waits_on="human:sam",
                      change={"branch": "fix"})]),
    "github-issues": ([today("acme/app#9", title="Uploads fail", url=ISSUE, status_category="todo", raw_status="open", owner="sam", waiting_on="human:sam",
                             task_description=f"Created from {ISSUE}")],
                      [moved("acme/app#9", "request", title="Uploads fail", url=ISSUE, state="todo", source_state="open", owner="sam", waits_on="human:sam")]),
    "paperclip": ([today("OPS-12", title="Write the letter", url=PAPER, status_category="in_progress", raw_status="in_progress", owner="agent:builder",
                         waiting_on="agent:builder", task_refs=["OPS-12"], cards=[{
                             "id": CARD, "kind": "ask_user_questions", "question": Q["prompt"], "answer_how": "Answer it in Paperclip.", "url": f"{PAPER}#q",
                             "asked_at": NOW - 3600, "buttons": [{"id": "x", "label": "Friday"}, {"id": "y", "label": "Monday: After the holiday."}],
                             "form": {"version": V, "type": "questions", "questions": [{**Q, "options": PICK}]}}])],
                  [moved("OPS-12", "work", title="Write the letter", url=PAPER, state="in_progress", source_state="in_progress", owner="agent:builder",
                         waits_on="agent:builder", refs=["OPS-12"], addresses=["paperclip:OPS-12"]),
                   moved(CARD, "question", title=Q["prompt"], url=f"{PAPER}#q", state="todo", waits_on="human:sam", own_task=False,
                         links=[{"type": "about", "to": "paperclip:OPS-12"}],
                         question={"text": Q["prompt"], "status": "open", "options": PICK, "asked_at": AT, "how_to_answer": "Answer it in Paperclip.",
                                   "form": {"version": V, "type": "questions", "questions": [{**Q, "options": PICK}]}})]),
    "hermes-asks": ([today("D-5", title="Send the letter on Friday?", status_category="todo", raw_status="open", waiting_on="human:sam", own_task=None,
                           question="Send the letter on Friday?", answer_how="Reply in Telegram with", reply_code="D-5",
                           decision={"options": ["Yes", "No"], "pick": "Yes", "status": "open", "context": "The print shop closes on Saturday.",
                                     "created_at": NOW - 3600, "asked_in": {"kind": "telegram", "name": "Letters", "ref": "12"}})],
                    [moved("D-5", "question", title="Send the letter on Friday?", state="todo", source_state="open", waits_on="human:sam", own_task=False,
                           question={"text": "Send the letter on Friday?", "code": "D-5", "status": "open", "how_to_answer": "Reply in Telegram with", "pick": "a",
                                     "options": [{"id": "a", "label": "Yes"}, {"id": "b", "label": "No"}], "details": "The print shop closes on Saturday.",
                                     "asked_at": AT, "asked_in": {"kind": "topic", "name": "Letters", "address": "https://t.me/c/1/12"},
                                     "form": {"version": V, "type": "questions", "questions": [
                                         {"id": "q1", "prompt": "Send the letter on Friday?", "required": True, "mode": "single", "other": True,
                                          "options": [{"id": "a", "label": "Yes"}, {"id": "b", "label": "No"}]}]}})]),
    "hermes-threads": ([today("sig-1", title="Tell the owner how it went", status_category="todo", raw_status="promise", owner="agent:hermes", waiting_on="agent:hermes",
                              own_task=None, task_key="DEMO-1", follow_up=True)],
                       [moved("sig-1", "follow_up", title="Tell the owner how it went", state="todo", source_state="promise", owner="agent:hermes",
                              waits_on="agent:hermes", own_task=False, task="DEMO-1")]),
    "wiki": ([], [{"id": "Projects/Demo.md", "version": 1, "kind": "context", "title": "Demo", "state": "todo", "fingerprint": "f", "project": "DEMO",
                   "context": {"page": "Projects/Demo.md", "summary": "Letters for the shop.", "topics": [{"name": "Print", "page": "Projects/Print.md", "line": "Where we print"}]}}]),
}
NOTES = [{"project_key": "DEMO", "hub": "Projects/Demo.md", "summary": "Letters for the shop.",
          "topics": [{"name": "Print", "path": "Projects/Print.md", "line": "Where we print"}]}]
RUN = {"outcome": "good", "records": 2, "every_minutes": 5}


async def seen(make_app, client_for, source, way):
    """Everything the screens read, on a board that has only this source."""
    app, repo = access_app(lambda **k: make_app(answer_enabled=True, nudge_enabled=True, paperclip_notes="DEMO", paperclip_answers="DEMO", **k))
    old, new = BOTH[source]
    async with client_for(app) as c:
        async def call(method, path, body=None, headers=None):
            r = await c.request(method, path, json=body, headers=headers or owner())
            assert r.status_code == 200, (path, r.text)
            return r.json()
        await repo.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
        if source == "hermes-threads":  # a step an agent owes, on a task somebody else made
            await repo.execute("insert into tasks(id, project_id, seq, key, summary, description, done_when, status, owner, waiting_on, reporter, last_activity_at, created_at, updated_at) "
                               "values (1, 1, 1, 'DEMO-1', 'The letters', 'Send them.', 'They are sent.', 'in_progress', 'agent:hermes', 'agent:hermes', 'sam', 1, 1, 1)")
        if way == "before":
            key = bearer(await add_token(repo, name="key", scopes="ingest", source=source))
            for _ in range(2):  # a worker joins its item's task on the next run
                await call("POST", "/api/ingest", {"source": source, "items": old, **({"contexts": NOTES} if source == "wiki" else {})}, key)
            await call("POST", "/api/ingest/messages", {"contract": 1, "id": "r1", "type": "run.report", "run": RUN}, key)
        else:
            got = await gateway.take_in(repo, {"source": source, "commands": sorted(kinds.source(source).takes), "messages": [
                *({"id": f"m{n}", "seq": n, "at": NOW, "type": "record.changed", "record": r} for n, r in enumerate(new, 1)),
                {"id": "run", "seq": 99, "at": NOW, "type": "run.report", "run": RUN}]}, now=NOW)
            assert {r["result"] for r in got["results"]} == {"applied"}, got
        paths = ["/api/needs-you?limit=20", "/api/projects/DEMO/tasks", "/api/sources", "/api/projects/DEMO/context"]
        for t in await repo.query("select key from tasks order by id"):
            paths += [f"/api/tasks/{t['key']}", f"/api/tasks/{t['key']}/messages"]
        return {p.split("?")[0]: await call("GET", p) for p in paths}


async def test_the_page_test_compares_what_the_board_says_now(make_app, client_for):
    said = {s: {way: await seen(make_app, client_for, s, way) for way in ("before", "after")} for s in BOTH}
    text = json.dumps(said, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    if os.environ.get("MOVED_WRITE"):
        FILE.write_text(text)
    assert FILE.read_text() == text, "what the board answers changed: write the file again (see the top) and run web/src/moved.test.tsx"


@pytest.mark.parametrize("source", ["orca", "kanban", "github", "github-issues", "hermes-asks"])
async def test_the_day_it_moves_everything_stays_where_it_was(repo, source):
    """The records are on the board already when the source sends them the new way: no second task and no second question."""
    await repo.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
    old, new = BOTH[source]
    for _ in range(2):
        await ingest_items(repo, source=source, items=[ItemIn(**i) for i in old], actor="t", via="t", now=NOW - 60)
    counts = "select (select count(*) from tasks) as tasks, (select count(*) from items) as items, (select count(*) from decisions) as decisions"
    was, places = await repo.query(counts), await repo.query("select external_id, task_id from items order by id")
    got = await gateway.take_in(repo, {"source": source, "commands": ["answer"], "messages": [
        {"id": f"m{n}", "seq": n, "at": NOW, "type": "record.changed", "record": r} for n, r in enumerate(new, 1)]}, now=NOW)
    assert {r["result"] for r in got["results"]} == {"applied"}, got
    assert await repo.query(counts) == was and await repo.query("select external_id, task_id from items order by id") == places
    assert all(r["record_kind"] for r in await repo.query("select record_kind from items"))
    if source == "hermes-asks":
        [d] = await decision_views(repo, "d.reply_code = 'D-5'")
        assert d["answer_at"] == {"source": source, "ref": "D-5", "url": None, "page": True, "gateway": True}


async def test_a_source_that_never_showed_life_says_nothing_about_its_agents(repo):
    """Paperclip sends no sign of life, so its work must not read `Running` once it has moved."""
    await repo.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
    for source in ("paperclip", "orca"):
        await gateway.take_in(repo, {"source": source, "messages": [
            {"id": f"m{n}", "seq": n, "at": NOW, "type": "record.changed", "record": r} for n, r in enumerate(BOTH[source][1], 1)]}, now=NOW)
    said = {(i["source"], "agent" in kinds.for_screen(i)) for r in await load_tasks(repo) for i in r["items"] if i["record_kind"] in ("work", "run")}
    assert said == {("paperclip", False), ("orca", True)}


async def test_a_record_set_aside_or_skipped_leads_to_its_page(make_app, client_for):
    app, repo = access_app(make_app)
    await repo.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
    run = {"outcome": "partly_good", "skipped": [{"id": "OPS-12", "reason": "no title"}, {"id": "OPS-13", "reason": "no title"}]}
    await gateway.take_in(repo, {"source": "paperclip", "messages": [
        {"id": "m1", "seq": 1, "at": NOW, "type": "record.changed", "record": BOTH["paperclip"][1][0]},
        {"id": "m2", "seq": 2, "at": NOW, "type": "run.report", "run": run}]}, now=NOW)

    class Gateway:
        async def overview(self):
            return json.dumps({"status": 200, "body": {"sources": [{"name": "paperclip", "set_aside": [{"id": "x", "record": "OPS-12"}, {"id": "y", "record": None}]}]}})

        async def switches(self):
            return json.dumps({"status": 200, "body": {"sources": {"paperclip": True}}})
    app.state.gateway = Gateway()
    async with client_for(app) as c:
        [s] = (await c.get("/api/sources", headers=owner())).json()["sources"]
        [g] = (await c.get("/api/ingest/gateway", headers=owner())).json()["sources"]
    assert (s["route"], [x.get("url") for x in s["skipped"]]) == ("gateway", [PAPER, None])
    assert [a.get("url") for a in g["set_aside"]] == [PAPER, None]
