"""Answering a question in words on the board (loopboard#130): one with no D-code, on a task or an epic."""
import json

import pytest

from loopboard import questions
from loopboard.app import get_front_desk
from tests.test_auth import NOW, access_app, add_token, bearer
from tests.test_reads import mk_epic, mk_item, mk_task
from tests.test_runner_queue import key_of, owner

AGENTS = {"builder": "hermes"}
Q = "Which shop goes first?"


def setup(make_app, agents=AGENTS, nudge=True, answers=True, **kw):
    return access_app(lambda **k: make_app(nudge_enabled=nudge, bump_agents=agents, answer_enabled=answers, front_desk="reception", **kw, **k))


async def asks(repo, table, id_, question=Q, waiter="human:owner", **kw):
    await repo.execute(f"update {table} set question = ?, answer_how = 'Reply in chat:', reply_code = ?, waiting_on = ? where id = ?",
                       (question, kw.get("code", "SHOP?"), waiter, id_))
    if table == "tasks":
        await repo.execute("update tasks set ask_kind = 'decide', owner = ? where id = ?", (kw.get("owner", "owner"), id_))


async def read(c, path):
    return (await c.get(path, headers=owner())).json()


async def say(c, key, text="The second one", kind="answer", question=Q, subject="tasks", **more):
    return await c.post(f"/api/{subject}/{key}/question", json={"kind": kind, "text": text, "question": question, **more}, headers=owner())


async def refs(c):
    return [r["ref"] for r in await read(c, "/api/needs-you")]


async def pulled(c, repo, runner="hermes"):
    await repo.execute("delete from api_tokens where name = ?", (runner,))
    tok = await add_token(repo, runner, f"runner:{runner}")
    return (await c.get(f"/api/runners/{runner}/messages", headers=bearer(tok))).json()["messages"]


async def ack(c, repo, mid, state, runner="hermes", **more):
    await repo.execute("delete from api_tokens where name = ?", (runner,))
    tok = await add_token(repo, runner, f"runner:{runner}")
    r = await c.post(f"/api/runners/{runner}/messages/{mid}/ack", json={"state": state, "evidence": "ok", **more}, headers=bearer(tok))
    assert r.status_code == 200, r.text


async def test_a_question_nobody_has_goes_to_the_front_desk_and_leaves_needs_you(make_app, client_for):
    app, repo = setup(make_app)
    t = await mk_task(repo, summary="Open the shops")
    await asks(repo, "tasks", t)
    key = await key_of(repo, t)
    async with client_for(app) as c:
        assert await refs(c) == [key]
        assert await read(c, f"/api/tasks/{key}/question") == {
            "question": Q, "code": "SHOP?", "answerable": True, "choices": [], "to": {"agent": None, "through": "reception"}, "can_send": True, "messages": []}
        r = await say(c, key, "The second one.\nThen the first.")
        assert r.status_code == 201, r.text
        assert (r.json()["text"], r.json()["state"], r.json()["through"]) == ("The second one.\nThen the first.", "queued", "reception")
        assert await refs(c) == []
        page = await read(c, f"/api/tasks/{key}")
        assert (page["waiting_on"], page["ask"], page["question"]) == ("agent:reception", None, None)
        [m] = await pulled(c, repo)
        assert (m["kind"], m["target"], m["task_key"]) == ("comment", f"task:{key}", key)
        for words in (Q, "Answer: The second one.\nThen the first.", f"Task: {key}, Open the shops", f"/#/task/{key}", "No agent has this task yet"):
            assert words in m["text"]
        assert m["about"] == {"kind": "answer", "question": Q, "text": "The second one.\nThen the first."}
        await ack(c, repo, m["id"], "delivered")
        assert (await read(c, f"/api/tasks/{key}"))["question_messages"][0]["state"] == "delivered"
        await ack(c, repo, m["id"], "acted", reply="Started on it.")
        page = await read(c, f"/api/tasks/{key}")
        assert (page["question_messages"][0]["state"], page["question_messages"][0]["reply"]) == ("acted", "Started on it.")
        assert page["last"]["message"]["about"]["question"] == Q
        # A second tap, and words nobody asks any more.
        assert ((await say(c, key)).status_code, (await say(c, key)).json()["error"]) == (409, "already_answered")
        assert (await say(c, key, question="Another?")).json()["error"] == "changed"
        # The front desk can be nudged about it afterwards, though BUMP_AGENTS does not name it.
        assert (await read(c, f"/api/tasks/{key}/messages"))["runner"] == "hermes"
    assert (await repo.first("select count(*) as n from runner_messages"))["n"] == 1


async def test_the_responsible_agent_is_named_and_waited_on(make_app, client_for):
    app, repo = setup(make_app)
    known, other, card = [await mk_task(repo) for _ in range(3)]
    await asks(repo, "tasks", known, owner="agent:Builder")
    await asks(repo, "tasks", other, owner="agent:stranger")
    await asks(repo, "tasks", card)
    await mk_item(repo, "t_1", task_id=card, waiting_on="agent:coder")
    await repo.execute("update items set owner = 'agent:coder'")
    async with client_for(app) as c:
        seen = []
        for t in (known, other, card):
            key = await key_of(repo, t)
            to = (await read(c, f"/api/tasks/{key}/question"))["to"]
            assert (await say(c, key)).status_code == 201
            m = await repo.first("select runner, target from runner_messages order by id desc limit 1")
            seen.append((to["agent"], to["through"], m["runner"], m["target"] == f"task:{key}", (await repo.first("select waiting_on from tasks where id = ?", (t,)))["waiting_on"]))
    assert seen == [("Builder", "reception", "hermes", True, "agent:Builder"), ("stranger", "reception", "hermes", True, "agent:reception"),
                    ("coder", None, "hermes", False, "agent:coder")]


async def test_an_epic_question_is_answered_as_an_epic(make_app, client_for):
    app, repo = setup(make_app)
    e = await mk_epic(repo, title="Spring sale")
    await asks(repo, "epics", e)
    async with client_for(app) as c:
        assert await refs(c) == ["DEMO-E1"]
        assert (await read(c, "/api/epics/DEMO-E1"))["ask"]["question"] == Q
        assert (await say(c, "DEMO-E1", "What does first mean?", "ask", subject="epics")).status_code == 201
        assert await refs(c) == ["DEMO-E1"]
        assert (await say(c, "DEMO-E1", subject="epics")).status_code == 201
        assert await refs(c) == []
        page = await read(c, "/api/epics/DEMO-E1")
        assert "ask" not in page and [m["kind"] for m in page["question_messages"]] == ["answer", "ask"]
        assert page["epic"]["waiting_on"] == "agent:reception"
        m = (await pulled(c, repo))[-1]
        assert (m["target"], m["task_key"], m["task_summary"]) == ("task:DEMO-E1", "DEMO-E1", "Spring sale")
        assert m["task_url"].endswith("/#/epic/DEMO-E1") and "Epic: DEMO-E1, Spring sale" in m["text"]
        await ack(c, repo, m["id"], "acted", reply="Done.")
        assert (await read(c, "/api/epics/DEMO-E1"))["question_messages"][0]["reply"] == "Done."


async def test_asking_back_leaves_the_question_open(make_app, client_for):
    app, repo = setup(make_app)
    t = await mk_task(repo)
    await asks(repo, "tasks", t)
    key = await key_of(repo, t)
    async with client_for(app) as c:
        assert (await say(c, key, "What is the second shop?", "ask")).status_code == 201
        assert await refs(c) == [key]
        page = await read(c, f"/api/tasks/{key}")
        assert (page["waiting_on"], page["ask"]["question"], page["question_messages"][0]["kind"]) == ("human:owner", Q, "ask")
        assert "This is not the answer" in (await pulled(c, repo))[0]["text"]


async def test_asking_back_about_a_d_code(make_app, client_for):
    from tests.test_reads_decisions import mk_decision
    app, repo = setup(make_app)
    t = await mk_task(repo)
    await mk_decision(repo, "D-5", task_id=t, question="Blue or green?")
    key = await key_of(repo, t)
    async with client_for(app) as c:
        got = await read(c, f"/api/tasks/{key}/question?code=D-5")
        assert (got["answerable"], got["can_send"]) == (False, True)
        assert (await say(c, key, question="Blue or green?", code="D-5")).status_code == 422  # answered on its decision
        assert (await say(c, key, "Which blue?", "ask", question="Blue or green?", code="D-5")).status_code == 201
        assert "Question (D-5): Blue or green?" in (await pulled(c, repo))[0]["text"]
    assert (await repo.first("select status from decisions"))["status"] == "open"


async def test_a_sync_of_its_issue_does_not_bring_an_answered_question_back(make_app, client_for):
    app, repo = setup(make_app)
    t = await mk_task(repo)
    i = await mk_item(repo, "acme/app#4", source="github-issues", task_id=t, cat="todo", waiting_on="human:owner")
    await repo.execute("update tasks set origin_item_id = ? where id = ?", (i, t))
    await asks(repo, "tasks", t)
    key = await key_of(repo, t)
    tok = await add_token(repo, "sync", "ingest", source="github-issues")

    async def sync(c, **kw):
        item = {"external_id": "acme/app#4", "title": "t", "url": "https://x.example/4", "status_category": "todo", "raw_status": "open", "waiting_on": "human:owner",
                "project_key": "DEMO", "own_task": True, "last_activity_at": "2027-01-15T08:00:00Z", **kw}
        r = await c.post("/api/ingest", json={"source": "github-issues", "items": [item]}, headers=bearer(tok))
        assert r.status_code == 200, r.text
    async with client_for(app) as c:
        await say(c, key)
        await sync(c, raw_status="labeled")
        assert await refs(c) == []
        assert (await read(c, f"/api/tasks/{key}"))["waiting_on"] == "agent:reception"


async def test_a_front_desk_that_sorts_issues_still_has_the_answered_task(make_app, client_for):
    """The issue's own waiter is the same agent: the task must not read as one nobody has."""
    app, repo = setup(make_app)
    t = await mk_task(repo)
    await mk_item(repo, "acme/app#4", source="github-issues", task_id=t, cat="backlog", waiting_on="agent:reception")
    await asks(repo, "tasks", t)
    key = await key_of(repo, t)
    async with client_for(app) as c:
        await say(c, key)
        page = await read(c, f"/api/tasks/{key}")
    assert (page["waiting_on"], page.get("not_started")) == ("agent:reception", None)


async def test_a_blocked_card_is_answered_until_it_stands_another_way(make_app, client_for):
    app, repo = setup(make_app)
    t = await mk_task(repo, waiting_on="human:owner")
    await mk_item(repo, "t_9", task_id=t, cat="blocked", reason="needs_input", waiting_on="human:owner")
    key = await key_of(repo, t)
    async with client_for(app) as c:
        [row] = await read(c, "/api/needs-you")
        assert row["question"] == "What should card t_9 do next?" and row["in_words"]
        assert (await say(c, key, "Try again", question=row["question"])).status_code == 201
        assert (await say(c, key, "Try again", question=row["question"])).status_code == 409
        await repo.execute("update tasks set waiting_on = 'human:owner'")  # the next sync says so again
        await repo.execute("update items set updated_at = ?", (NOW + 50,))
        assert await refs(c) == []
        await repo.execute("update items set next_step = 'No access to the shop'")
        assert await refs(c) == [key]  # another reason is another question
        assert (await read(c, f"/api/tasks/{key}/question"))["reason"] == "No access to the shop"
        await say(c, key, "Ask for it", question=row["question"])
        assert "Why it stopped: No access to the shop" in (await pulled(c, repo))[-1]["text"]


async def test_choices_of_a_question_come_as_choices(make_app, client_for):
    app, repo = setup(make_app)
    t = await mk_task(repo)
    i = await mk_item(repo, "helper#7", source="orca", task_id=t, cat="blocked", reason="needs_input", waiting_on="human:owner")
    await repo.execute("update items set next_step = 'Red or blue?', ask_options = ? where id = ?", (json.dumps(["Red", "Blue"]), i))
    key = await key_of(repo, t)
    async with client_for(app) as c:
        got = await read(c, f"/api/tasks/{key}/question")
        assert (got["question"], got["choices"], got["can_send"]) == ("Red or blue?", ["Red", "Blue"], True)
        assert (await say(c, key, "Blue", question="Red or blue?")).status_code == 201
        assert [m["target"] for m in await pulled(c, repo, "orca")] == ["orca:helper#7"]
        assert (await read(c, f"/api/tasks/{key}"))["ask"] is None


async def test_an_answer_that_did_not_arrive_opens_the_question_again(make_app, client_for):
    app, repo = setup(make_app, paperclip_notes="DEMO")
    t = await mk_task(repo)
    await mk_item(repo, "DEMO-77", source="paperclip", task_id=t, waiting_on="agent:planner")
    await repo.execute("update items set owner = 'agent:planner'")
    await asks(repo, "tasks", t)
    key = await key_of(repo, t)
    async with client_for(app) as c:
        await say(c, key)
        m = await repo.first("select id, runner from runner_messages")
        assert m["runner"] == "paperclip" and await refs(c) == []
        await ack(c, repo, m["id"], "not_sent", "paperclip", reason="agent_off")
        assert await refs(c) == [key]
        page = await read(c, f"/api/tasks/{key}")
        assert (page["ask"]["question"], page["ask"]["reply_code"], page["waiting_on"]) == (Q, "SHOP?", "human:owner")
        assert (page["question_messages"][0]["state"], page["question_messages"][0]["not_sent_reason"]) == ("not_sent", "agent_off")
        assert (await say(c, key, "Again")).status_code == 201  # and can be answered once more
        await repo.execute("update question_messages set created_at = ? where returned_at is null", (NOW - 90000,))
    assert await questions.settle(repo, now=NOW) == 1 and await questions.settle(repo, now=NOW) == 0


async def test_who_may_and_when(make_app, client_for):
    for kw, why in (({"nudge": False}, "nudge_off"), ({"agents": None}, "no_road"), ({"answers": False}, "answers_off")):
        app, repo = setup(make_app, **kw)
        t = await mk_task(repo)
        await asks(repo, "tasks", t)
        key = await key_of(repo, t)
        async with client_for(app) as c:
            got = await read(c, f"/api/tasks/{key}/question")
            assert (got["can_send"], got["why"]) == (False, why)
            r = await say(c, key)
            assert (r.status_code, r.json()["error"]) == (409, why)
            assert await refs(c) == [key]
    app, repo = setup(make_app)
    t = await mk_task(repo)
    await asks(repo, "tasks", t)
    tok = await add_token(repo, "bot", "read,write")
    async with client_for(app) as c:
        r = await c.post(f"/api/tasks/{await key_of(repo, t)}/question", json={"kind": "answer", "text": "x", "question": Q}, headers=bearer(tok))
        assert r.status_code == 403
        assert (await c.get("/api/tasks/DEMO-99/question", headers=owner())).status_code == 404


async def test_buttons_stay_buttons(make_app, client_for):
    """A pull request to merge and a Confirm done are no questions in words."""
    app, repo = setup(make_app)
    pr, done = await mk_task(repo, waiting_on="human:owner"), await mk_task(repo, status="done", waiting_on="human:owner")
    await mk_item(repo, "acme/app#5", source="github", task_id=pr, cat="review", waiting_on="human:owner")
    async with client_for(app) as c:
        assert not [r for r in await read(c, "/api/needs-you") if r.get("in_words")]
        for t in (pr, done):
            assert (await read(c, f"/api/tasks/{await key_of(repo, t)}/question"))["can_send"] is False


@pytest.mark.parametrize("value, name", [(None, "front-desk"), ("", "front-desk"), (" Agent:Reception ", "reception"), ("two words", "front-desk")])
def test_the_front_desk_has_a_neutral_name_by_default(value, name):
    from types import SimpleNamespace
    assert get_front_desk(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()), scope={"env": SimpleNamespace(FRONT_DESK_AGENT=value)})) == name
