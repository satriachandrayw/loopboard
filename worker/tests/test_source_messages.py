"""What he sends from a task whose work is on a source that uses the gateway (docs/gateway.md, What he sends)."""
import json

import pytest

from loopboard import source_answers
from loopboard.gateway import _iso
from loopboard.reads import load_tasks, task_detail
from tests.test_auth import NOW, access_app, add_token, bearer
from tests.test_gateway import changed
from tests.test_gateway_kinds import link, ours, send
from tests.test_runner_queue import owner

ALL = ["note", "answer", "send_back", "revise", "cancel", "merge", "close", "validate"]
PULL = "https://github.com/acme/app/pull/7"


class Line:
    """The gateway's end: one line per source, and the same id is the same command."""

    def __init__(self):
        self.given, self.fails = {}, []

    async def give(self, source, text):
        c = json.loads(text)
        if self.fails:
            how = self.fails.pop(0)
            if how == "lost":  # it took it, and the answer never came
                self.given[c["id"]] = {"at": _iso(NOW), **c}
            if how != "switched_off":
                raise RuntimeError("no answer")
            return json.dumps({"status": 409, "body": {"error": "switched_off", "detail": "off"}})
        return json.dumps({"status": 200, "body": self.given.setdefault(c["id"], {"at": _iso(NOW), **c})})


@pytest.fixture
async def page(make_app, client_for):
    line = Line()
    app, repo = access_app(lambda **k: make_app(gateway=line, nudge_enabled=True, answer_enabled=True, **k))
    await repo.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
    async with client_for(app) as c:
        c.repo, c.line, c.app = repo, line, app
        yield c


async def item(repo, seq=1, rid="7", commands=ALL, source="orca", **more):
    from loopboard import gateway
    got = await gateway.take_in(repo, {"source": source, "commands": commands, "messages": [changed(seq, rid, **{
        "project": "DEMO", "own_task": True, "state": "in_progress", "owner": "agent:helper", "title": "Ship", "last_activity_at": _iso(NOW - 900),
        "shown_as": f"helper#{rid}", **more})]}, now=NOW)
    assert [r["result"] for r in got["results"]] == ["applied"], got


async def press(page, kind="comment", text="Please add a test.", key="DEMO-1"):
    return await page.post(f"/api/tasks/{key}/messages", json={"kind": kind, **({"text": text} if text else {})}, headers=owner())


async def messages(page, key="DEMO-1"):
    return (await page.get(f"/api/tasks/{key}/messages", headers=owner())).json()


async def told(page, command, status, rev=1, **more):
    got = await source_answers.take_outcomes(page.repo, {"source": "orca", "commands": [
        {**page.line.given[command], "status": status, "rev": rev, "changed_at": _iso(NOW), **more}]}, now=NOW)
    assert got == {"used": [command]}


async def test_a_nudge_goes_to_the_gateway_with_the_sources_own_id_and_never_to_the_old_queue(page):
    await item(page.repo, done_when="The page opens.\nCheck: open it")
    q = await messages(page)
    assert (q["runner"], q["target"], q["tracked_only"], q["declared"]) == ("orca", "orca:7", False, sorted(ALL))
    r = await press(page)
    assert r.status_code == 201, r.text
    m = r.json()
    assert (m["kind"], m["state"], m["runner"], m["target"], m["text"]) == ("comment", "queued", "orca", "orca:7", "Please add a test.")
    [c] = page.line.given.values()
    assert (c["kind"], c["record"], c["text"], c["from"]) == ("note", "7", "Please add a test.", "human:owner@example.com")
    assert c["task"]["key"] == "DEMO-1" and c["task"]["done_when"] == ["The page opens.", "Check: open it"] and c["task"]["url"].endswith("/#/task/DEMO-1")
    assert await page.repo.query("select * from runner_messages") == []
    assert (await messages(page))["messages"][0]["command"] == c["id"]


async def test_the_old_queue_of_a_source_that_moved_gets_nothing_more(page):
    """The script that emptied it may go on asking: it finds nothing, so nothing is sent by both."""
    await item(page.repo)
    await press(page)
    key = bearer(await add_token(page.repo, name="r", scopes="runner:orca"))
    assert (await page.get("/api/runners/orca/messages", headers=key)).json() == {"messages": []}


@pytest.mark.parametrize("kind, text, theirs", [("send_back", "Do it again", "send_back"), ("validate", None, "validate"), ("revise", "Shorter", "revise"), ("cancel", None, "cancel")])
async def test_every_command_the_source_declared(page, kind, text, theirs):
    await item(page.repo)
    assert (await press(page, kind, text)).status_code == 201
    [c] = page.line.given.values()
    assert (c["kind"], c["record"], c.get("text")) == (theirs, "7", text)


async def test_one_it_did_not_declare_is_refused(page):
    await item(page.repo, commands=["note"])
    r = await press(page, "validate", None)
    assert (r.status_code, r.json()["detail"], page.line.given) == (409, "not_accepted", {})
    await item(page.repo, 2, commands=[])
    q = await messages(page)
    assert (q["runner"], q["tracked_only"], q["declared"]) == (None, True, [])
    assert (await press(page)).status_code == 409


async def test_a_message_to_a_worker_goes_to_its_item(page):
    await item(page.repo, 1, "7/ctx_a", kind="run", own_task=False, addresses=["orca:helper#7/ctx_a", "run:ctx_a"], waits_on="agent:helper")
    await item(page.repo, 2, links=[link("worked_by", "run:ctx_a")])
    await page.repo.execute("update items set task_id = null, filing = 'ignored' where external_id = 'helper#7'")
    await page.repo.execute("update tasks set origin_item_id = null")
    await press(page)
    assert [c["record"] for c in page.line.given.values()] == ["7"]


@pytest.mark.parametrize("kind, text", [("merge", None), ("close", "Not needed"), ("send_back", "One test misses")])
async def test_a_review_goes_to_the_agent_that_has_the_work_with_the_change(page, kind, text):
    await ours(page.repo, "acme/app#7", url=PULL, waiting_on="human:owner")
    await send(page.repo, changed(1, "7", project="DEMO", own_task=True, state="in_progress", links=[link("delivered_by", PULL)]), source="orca")
    await item(page.repo, 2, links=[link("delivered_by", PULL)])
    await page.repo.execute("update tasks set waiting_on = 'human:owner'")
    review = (await messages(page))["review"]
    assert (review["runner"], review["target"], review["pr"]) == ("orca", "orca:7", "github:acme/app#7")
    assert (await press(page, kind, text)).status_code == 201
    [c] = page.line.given.values()
    assert (c["kind"], c["record"], c["about"]) == (kind, "7", PULL)
    [m] = (await messages(page))["messages"]
    assert (m["pr"], m["pr_url"]) == ("github:acme/app#7", PULL)
    row = next(r for r in await load_tasks(page.repo, with_notes=True) if r["task"]["key"] == "DEMO-1")
    sent = json.loads(row["task"]["pending_flight"])
    assert (sent["kind"], sent["state"], sent["runner"]) == (kind, "queued", "orca")


async def test_a_review_goes_the_old_way_when_the_source_does_not_merge(page):
    await ours(page.repo, "acme/app#7", url=PULL, waiting_on="human:owner")
    await item(page.repo, commands=["note"], links=[link("delivered_by", PULL)])
    await page.repo.execute("update tasks set waiting_on = 'human:owner'")
    assert (await messages(page))["review"]["runner"] == "hermes"
    assert (await press(page, "merge", None)).status_code == 201 and not page.line.given


async def test_pressing_again_after_no_reply_is_one_message_and_the_same_words_later_are_a_new_one(page):
    await item(page.repo)
    page.line.fails = ["lost", "down"]
    for _ in range(2):
        r = await press(page)
        assert (r.status_code, r.json()["detail"]) == (503, "no_answer")
    assert (await messages(page))["messages"] == [] and len(page.line.given) == 1
    assert (await press(page)).status_code == 201
    assert len(page.line.given) == 1 == len((await messages(page))["messages"])
    assert (await press(page)).status_code == 201
    assert len(page.line.given) == 2 == len((await messages(page))["messages"])


async def test_a_source_that_is_switched_off_says_so(page):
    await item(page.repo)
    page.line.fails = ["switched_off"]
    r = await press(page)
    assert (r.status_code, r.json()["detail"]) == (409, "switched_off") and (await messages(page))["messages"] == []


async def test_what_became_of_it_shows_where_it_did(page):
    await item(page.repo)
    await press(page)
    [cid] = page.line.given

    async def note():
        [row] = await load_tasks(page.repo, with_notes=True)
        raw = row["task"]["note_flight"]
        return raw and {k: v for k, v in json.loads(raw).items() if k != "at"}

    async def lines():
        t = await task_detail(page.repo, key="DEMO-1", now=NOW, activity_limit=50)
        return [(r["kind"].removeprefix("task.message_"), r["message"]) for r in t["activity"] if r["type"] == "event" and r["kind"].startswith("task.message_")]
    assert await note() == {"state": "queued", "runner": "orca"}
    await told(page, cid, "waiting", reason="source_down", evidence="no answer")
    [m] = (await messages(page))["messages"]
    assert (m["state"], m["held_reason"]) == ("queued", "source_down")
    await told(page, cid, "delivered", 2, evidence="on item 7", ref="e9")
    assert await note() == {"state": "delivered", "runner": "orca"}
    await told(page, cid, "acted", 3, evidence="it answered", reply="Done, see the page.", reply_by="Helper")
    await told(page, cid, "delivered", 2)  # told again, late
    assert await note() is None
    [m] = (await messages(page))["messages"]
    assert (m["state"], m["reply"], m["reply_by"]) == ("acted", "Done, see the page.", "Helper")
    got = await lines()
    assert [k for k, _ in got] == ["acted", "delivered", "waits", "queued"]
    assert {(x["kind"], x["reply"]) for _, x in got} == {("comment", "Done, see the page.")}


async def test_the_newest_message_is_first_also_when_the_ones_before_it_went_the_old_way(page):
    await item(page.repo)
    await page.repo.execute("insert into runner_messages(runner, kind, task_id, target, text, created_by, created_at) values ('orca', 'comment', 1, 'orca:helper#7', 'Old', 'human:owner', ?)",
                            (NOW - 60,))
    await press(page, text="New")
    assert [m["text"] for m in (await messages(page))["messages"]] == ["New", "Old"]


async def test_one_that_was_not_sent_says_why(page):
    await item(page.repo)
    await press(page)
    [cid] = page.line.given
    await told(page, cid, "not_sent", reason="record_canceled", evidence="item 7 is canceled")
    [m] = (await messages(page))["messages"]
    assert (m["state"], m["not_sent_reason"], m["evidence"]) == ("not_sent", "record_canceled", "item 7 is canceled")
    [row] = await load_tasks(page.repo, with_notes=True)
    assert json.loads(row["task"]["note_flight"])["state"] == "not_sent"


async def test_a_board_that_failed_right_after_giving_it_learns_it_from_the_report(page):
    await item(page.repo)
    page.line.fails = ["lost"]
    await press(page)
    [cid] = page.line.given
    await told(page, cid, "delivered", evidence="on item 7")
    [m] = (await messages(page))["messages"]
    assert (m["command"], m["state"]) == (cid, "delivered")


async def test_a_note_on_a_task_that_waits_for_confirm_done_opens_it_again(page):
    page.app.state.bump_agents = {"helper": "orca"}
    await item(page.repo, commands=["note"])
    await page.repo.execute("update items set filing = 'ignored'")
    await page.repo.execute("update tasks set status = 'done', owner = 'agent:helper', waiting_on = 'human:owner'")
    assert (await press(page, text="The title is missing")).status_code == 201
    assert (await page.repo.first("select status from tasks"))["status"] == "in_progress"


async def test_a_task_he_wrote_about_is_never_taken_for_empty_and_keeps_its_messages_when_merged(page):
    from loopboard import empty_tasks
    await item(page.repo)
    await press(page)
    await page.repo.execute("update items set task_id = null, filing = 'unfiled'")
    await page.repo.batch(empty_tasks.cancel_stmts(1, item={"source": "orca", "external_id": "7"}, actor="t", via="t", now=NOW))
    assert (await page.repo.first("select status from tasks where id = 1"))["status"] != "canceled"
