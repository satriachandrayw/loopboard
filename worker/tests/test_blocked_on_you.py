"""A task blocked only because it waits on the owner reads "needs you" once, not "blocked" twice (issue #35).

Its `blocked` flag goes when every blocked link is one waiting on the owner's input (the links its
`blocked_needs_input` label lists); its reason says the link waits on him. A link blocked on anything else keeps
`blocked`. The epic takes its flags from its tasks, so it follows.
"""
from loopboard.derive import derive_epic, derive_task

NOW = 1_800_000_000


def it(cat, *, waiting="agent:a", blocked=None, source="orca", ext="bot#1"):
    return {"status_category": cat, "filing": "epic", "merged_at": None, "live_at": None, "waiting_on": waiting,
            "blocked_reason": blocked, "source": source, "external_id": ext, "url": None, "next_step": None}


def tk(waiting="agent:a", **kw):
    return {"id": 1, "key": "DEMO-1", "status": "todo", "waiting_on": waiting, "done_confirmed_at": None, **kw}


def ep():
    return {"manual_column": "todo", "stage": "build", "waiting_on": None, "done_confirmed_at": None, "done_at": None}


def test_blocked_on_the_owners_input_reads_needs_you_once():
    d = derive_task(tk(), [it("blocked", waiting="human:owner", blocked="needs_input"), it("todo", ext="bot#2")])
    assert d.status == "in_progress"
    assert d.flags == ["blocked_needs_input"]
    assert d.reason == "In progress: a linked item waits on you"


def test_blocked_on_something_else_keeps_blocked():
    d = derive_task(tk(), [it("blocked", waiting="source:ci", blocked="other")])
    assert d.flags == ["blocked"] and d.reason == "In progress: a linked item is blocked"
    # Blocked for its input, but waiting on an agent: not his turn.
    d = derive_task(tk(), [it("blocked", waiting="agent:a", blocked="needs_input")])
    assert d.flags == ["blocked"]


def test_one_link_on_him_and_one_blocked_elsewhere_says_both():
    d = derive_task(tk(), [it("blocked", waiting="human:owner", blocked="needs_input"),
                           it("blocked", waiting="source:ci", blocked="other", ext="bot#2")])
    assert d.flags == ["blocked", "blocked_needs_input"]
    assert d.reason == "In progress: a linked item is blocked"


def test_blocked_on_him_without_an_input_reason_keeps_blocked():
    # Waiting on him but not for his input (no ask to list): nothing names what he should do, so it stays blocked.
    d = derive_task(tk(), [it("blocked", waiting="human:owner", blocked="other")])
    assert d.flags == ["blocked"]


def test_a_running_link_beside_it_keeps_the_running_reason():
    d = derive_task(tk(), [it("blocked", waiting="human:owner", blocked="needs_input"), it("in_progress", ext="bot#2")])
    assert (d.flags, d.reason) == (["blocked_needs_input"], "In progress: a linked item is running")


async def _orca_on_him(repo, next_step="Which preset: the fast cut or the slow pan?"):
    from tests.test_reads import mk_epic, mk_item, mk_task
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, waiting_on="human:owner")
    o = await mk_item(repo, "bot#42", e, "blocked", source="orca", waiting_on="human:owner", reason="needs_input",
                      task_id=t)
    await repo.execute("update items set next_step = ? where id = ?", (next_step, o))


async def test_an_orca_item_on_his_input_is_the_tasks_ask(repo):
    # The card's waiting line agrees with its "needs you" label: it waits on him, with the item's question,
    # not "nothing to answer" (the Kanban card already got its own question this way).
    from loopboard import reads
    await _orca_on_him(repo)
    card = await reads.task_card(repo, key="DEMO-1", now=NOW)
    assert card["flags"] == ["blocked_needs_input"] and card["waits_on_you"] is True
    page = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    a = page["ask"]
    assert (a["ask_kind"], a["question"], a["missing_question"]) == ("decide", "Which preset: the fast cut or the slow pan?", False)
    assert a["answer_how"] == "Answer it in Orca, item bot#42." and a["reply_code"] is None


async def test_an_orca_item_with_no_question_still_names_where_to_answer(repo):
    from loopboard import reads
    await _orca_on_him(repo, next_step=None)
    a = (await reads.task_detail(repo, key="DEMO-1", now=NOW))["ask"]
    assert (a["question"], a["missing_question"]) == ("orca bot#42 needs your input", False)


def test_the_epic_follows_its_tasks():
    on_him = derive_task(tk(), [it("blocked", waiting="human:owner", blocked="needs_input")])
    assert derive_epic(ep(), [on_him], NOW).flags == ["blocked_needs_input"]
    stuck = derive_task(tk(), [it("blocked", waiting="source:ci", blocked="other")])
    assert derive_epic(ep(), [on_him, stuck], NOW).flags == ["blocked_needs_input", "blocked"]
