"""A task with an open decision for the owner waits on him (GitHub issue #35).

The rule lives in the Worker's read, so the board, the task page and MCP readers agree: an open task linked to a
decision still `open` (not its own ask's mirror) reads `waits_on_you`, carries the newest such decision as
`decision_ask`, and its page's `ask` is that decision. The Needs-you list keeps one row per decision (the ask's
own mirror task), so the card does not list a second time. Answered, the task reads as before.
"""
from loopboard import reads
from tests.test_reads import NOW, ask, mk_epic, mk_task
from tests.test_reads_decisions import mk_decision


async def _card(repo, key="DEMO-1"):
    return await reads.task_card(repo, key=key, now=NOW)


async def test_open_decision_makes_an_agent_task_wait_on_you(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="agent:builder")
    await mk_decision(repo, "D-7", task_id=t, at=NOW - 60, question="Approve the spec?", source="hermes-asks")
    card = await _card(repo)
    assert card["waits_on_you"] is True
    assert card["decision_ask"] == {"reply_code": "D-7", "question": "Approve the spec?", "asked_at": NOW - 60,
                                    "open": 1}
    assert card["waiting_on"] == "agent:builder"  # the stored waiter stays; the rule is a read field
    lanes = (await reads.tasks_board(repo, project_key="DEMO", now=NOW))["lanes"]
    tv = lanes[0]["tasks"]["todo"][0]
    assert tv["waits_on_you"] is True and tv["decision_ask"]["reply_code"] == "D-7"


async def test_task_page_asks_the_decision(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="agent:builder")
    await mk_decision(repo, "D-7", task_id=t, at=NOW - 60, question="Approve the spec?")
    await repo.execute("update decisions set answer_how = 'Pick a or b' where reply_code = 'D-7'")
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    a = out["ask"]
    assert (a["ask_kind"], a["question"], a["answer_how"], a["reply_code"], a["auto"]) == (
        "decide", "Approve the spec?", "Pick a or b", "D-7", False)
    assert a["decision"]["reply_code"] == "D-7" and a["decision"]["status"] == "open"
    assert out["waits_on_you"] is True and out["decision_ask"]["reply_code"] == "D-7"


async def test_answered_decision_reads_as_before(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="agent:builder")
    for n, status in enumerate(("answered", "picked_up", "done", "moot", "expired", "dropped", "failed")):
        await mk_decision(repo, f"D-{n + 1}", task_id=t, status=status, answer="yes")
    card = await _card(repo)
    assert card["waits_on_you"] is False and "decision_ask" not in card
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert out["ask"] is None and "decision_ask" not in out


async def test_newest_open_decision_is_the_one_shown(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e)
    await mk_decision(repo, "D-1", task_id=t, at=NOW - 900, question="Old?")
    await mk_decision(repo, "D-2", task_id=t, at=NOW - 60, question="New?")
    await mk_decision(repo, "D-3", task_id=t, at=NOW - 30, status="answered", question="Done?")
    da = (await _card(repo))["decision_ask"]
    assert (da["reply_code"], da["question"], da["open"]) == ("D-2", "New?", 2)


async def test_the_asks_own_mirror_task_keeps_its_own_ask(repo):
    """The mirror task of an ask carries the reply code itself: its own question already waits on the owner."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="human:owner")
    await ask(repo, "DEMO-1", question="Mirror question?", answer_how="Reply:", reply_code="D-7")
    await mk_decision(repo, "D-7", task_id=t, question="Mirror question?")
    card = await _card(repo)
    assert card["waits_on_you"] is True and "decision_ask" not in card


async def test_closed_task_does_not_wait_on_you(repo):
    e = await mk_epic(repo)
    for status in ("done", "canceled"):
        t = await mk_task(repo, epic_id=e, status=status, confirmed=NOW)
        await mk_decision(repo, f"D-{t}", task_id=t)
    lanes = (await reads.tasks_board(repo, project_key="DEMO", now=NOW))["lanes"]
    views = [v for lane in lanes for col in lane["tasks"].values() for v in col]
    assert views and all("decision_ask" not in v and not v["waits_on_you"] for v in views)


async def test_own_ask_comes_first_on_the_page(repo):
    """A task that already asks something of its own (a stored question) keeps that ask on its page; the
    decision still shows as `decision_ask`."""
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="human:owner")
    await ask(repo, "DEMO-1", question="Own question?", answer_how="Reply:", reply_code="D-1")
    await mk_decision(repo, "D-2", task_id=t, question="Linked decision?")
    out = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert out["ask"]["reply_code"] == "D-1"
    assert out["decision_ask"]["reply_code"] == "D-2"


async def test_needs_you_lists_the_decision_once(repo):
    """The ask's mirror task lists; the card the decision is linked to does not list a second time."""
    e = await mk_epic(repo)
    card = await mk_task(repo, epic_id=e, summary="the work", waiting_on="agent:builder")
    mirror = await mk_task(repo, summary="Approve the spec?", waiting_on="human:owner")
    await ask(repo, "DEMO-2", question="Approve the spec?", answer_how="Reply:", reply_code="D-7")
    await mk_decision(repo, "D-7", task_id=card, question="Approve the spec?")
    assert mirror
    rows = await reads.needs_you(repo, now=NOW)
    assert [(r["ref"], r["reply_code"]) for r in rows] == [("DEMO-2", "D-7")]
    page = await reads.needs_you_page(repo, now=NOW, limit=20)
    assert (page["total"], page["to_answer"]) == (1, 1)


async def test_no_field_without_an_open_decision(repo):
    e = await mk_epic(repo)
    await mk_task(repo, epic_id=e)
    assert "decision_ask" not in await _card(repo)
