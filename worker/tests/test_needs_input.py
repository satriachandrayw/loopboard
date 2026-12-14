"""The "blocked: needs your input" label names the task, its question (or PR, or Orca ask) and where to
answer it; a task waiting on the human with nothing to answer does not raise it (issue #15)."""
from loopboard import reads
from loopboard.derive import derive_epic, derive_task
from tests.test_reads import NOW, col, mk_epic, mk_item, mk_task

PR_URL = "https://github.com/owner/app/pull/238"
ORCA_ASK = "Merge PR #238 (sample pages first) to start the test?"


def it(source, ext, cat, *, waiting="agent:hermes", blocked=None, url=None, next_step=None, merged=None):
    return {"source": source, "external_id": ext, "status_category": cat, "filing": "epic", "merged_at": merged,
            "live_at": None, "waiting_on": waiting, "blocked_reason": blocked, "url": url, "next_step": next_step}


def tk(key, *, waiting="agent:hermes", question=None, status="todo"):
    return {"id": 1, "key": key, "status": status, "waiting_on": waiting, "question": question}


def ep():
    return {"manual_column": "todo", "stage": "build", "waiting_on": None, "done_confirmed_at": None, "done_at": None}


# --- derive: which tasks raise the label, and what each one asks ---

def test_stale_waiter_raises_no_label():
    d = derive_task(tk("APP-1", waiting="human:owner"), [it("github-issues", "owner/app#208", "backlog")])
    assert "blocked_needs_input" not in d.flags
    assert d.asks == [] and d.stale_wait is True


def test_open_pr_waiting_on_human_asks_for_review():
    d = derive_task(tk("APP-3"), [it("github", "owner/app#238", "review", waiting="human:owner", url=PR_URL)])
    assert "blocked_needs_input" in d.flags and d.stale_wait is False
    assert d.asks == [{"task_key": "APP-3", "kind": "pr", "text": "PR #238 waiting for your review",
                       "source": "github", "ref": "owner/app#238", "url": PR_URL}]


def test_orca_needs_you_item_asks_its_question_before_the_pr():
    d = derive_task(tk("APP-3"), [it("github", "owner/app#238", "review", waiting="human:owner", url=PR_URL),
                                  it("orca", "bot#105", "blocked", waiting="human:owner", blocked="needs_input",
                                     next_step=ORCA_ASK)])
    assert d.flags == ["blocked", "blocked_needs_input"]
    assert d.asks == [{"task_key": "APP-3", "kind": "input", "text": ORCA_ASK, "source": "orca",
                       "ref": "bot#105", "url": None}]


def test_stored_question_wins_and_is_answered_on_the_task():
    d = derive_task(tk("APP-4", waiting="human:owner", question="Which plan?"),
                    [it("github", "owner/app#9", "review", waiting="human:owner")])
    assert d.asks == [{"task_key": "APP-4", "kind": "question", "text": "Which plan?", "source": None,
                       "ref": None, "url": None}]


def test_unlinked_task_with_a_question_raises_the_label():
    d = derive_task(tk("APP-5", waiting="human:owner", question="Go?"), [])
    assert d.flags == ["blocked_needs_input"] and d.asks[0]["kind"] == "question"


def test_blocked_input_item_waiting_on_an_agent_is_not_your_input():
    d = derive_task(tk("APP-6"), [it("github-issues", "owner/app#7", "blocked", blocked="needs_input")])
    assert d.flags == ["blocked"] and d.asks == []


def test_merged_pr_is_no_review_ask():
    d = derive_task(tk("APP-7", waiting="human:owner"),
                    [it("github", "owner/app#5", "review", waiting="human:owner", merged=NOW)])
    assert d.asks == [] and "blocked_needs_input" not in d.flags


def test_epic_lists_every_asking_task_and_only_those():
    tasks = [derive_task(tk("APP-1", waiting="human:owner"), [it("github-issues", "owner/app#208", "backlog")]),
             derive_task(tk("APP-2", waiting="human:owner"), [it("github-issues", "owner/app#82", "backlog")]),
             derive_task(tk("APP-3"), [it("github", "owner/app#238", "review", waiting="human:owner", url=PR_URL)])]
    d = derive_epic(ep(), tasks, NOW)
    assert "blocked_needs_input" in d.flags
    assert [a["task_key"] for a in d.needs_input] == ["APP-3"]


def test_epic_whose_only_human_waiter_has_no_question_shows_no_label():
    d = derive_epic(ep(), [derive_task(tk("APP-1", waiting="human:owner"), [])], NOW)
    assert "blocked_needs_input" not in d.flags and d.needs_input == []


def test_canceled_task_asks_nothing():
    d = derive_task(tk("APP-8", waiting="human:owner", question="Still?", status="canceled"), [])
    assert d.asks == [] and d.stale_wait is False


# --- reads: the epic shape from issue #15, two stale waiters plus one task with an open PR ---

async def _e1(repo, *, orca=False):
    e = await mk_epic(repo, key="DEMO-E1")
    stale = []
    for n in ("208", "82"):
        t = await mk_task(repo, epic_id=e, summary=f"umbrella {n}", waiting_on="human:owner", last=NOW - 60)
        await mk_item(repo, f"owner/app#{n}", e, "backlog", source="github-issues", waiting_on="agent:hermes",
                      task_id=t, last=NOW - 60)
        stale.append(t)
    t3 = await mk_task(repo, epic_id=e, summary="paywall test", waiting_on="agent:hermes")
    pr = await mk_item(repo, "owner/app#238", e, "review", source="github", waiting_on="human:owner", task_id=t3)
    await repo.execute("update items set url = ? where id = ?", (PR_URL, pr))
    if orca:
        o = await mk_item(repo, "bot#105", e, "blocked", source="orca", waiting_on="human:owner",
                          reason="needs_input", task_id=t3)
        await repo.execute("update items set next_step = ? where id = ?", (ORCA_ASK, o))
    return e, stale, t3


async def test_e1_board_card_names_the_pr_task_not_the_stale_waiters(repo):
    await _e1(repo)
    [card] = col(await reads.board(repo, now=NOW), "review")["cards"]
    assert "blocked_needs_input" in card["flags"]
    assert card["needs_input"] == [{"task_key": "DEMO-3", "kind": "pr", "text": "PR #238 waiting for your review",
                                    "source": "github", "ref": "owner/app#238", "url": PR_URL}]


async def test_e1_epic_page_and_task_page_carry_the_ask(repo):
    await _e1(repo, orca=True)
    ed = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    want = [{"task_key": "DEMO-3", "kind": "input", "text": ORCA_ASK, "source": "orca", "ref": "bot#105",
             "url": None}]
    assert ed["epic"]["needs_input"] == want
    by = {t["key"]: t for t in ed["tasks"]}
    assert by["DEMO-3"]["needs_input"] == want
    assert "needs_input" not in by["DEMO-1"] and "blocked_needs_input" not in by["DEMO-1"]["flags"]
    td = await reads.task_detail(repo, key="DEMO-3", now=NOW)
    assert td["needs_input"] == want and "blocked_needs_input" in td["flags"]


async def test_e1_stale_waiters_list_as_waiting_on_you_no_question(repo):
    _, stale, t3 = await _e1(repo)
    for t in stale:  # an epic and a goal keep them on the default view; Backlog tasks never list (#16)
        await repo.execute("update tasks set goal = 'Umbrella' where id = ?", (t,))
    rows = {r["id"]: r for r in await reads.stalled(repo, now=NOW) if r["kind"] == "task"}
    assert set(rows) == set(stale)
    for t in stale:
        assert rows[t]["no_question"] is True and rows[t]["waiting_group"] == "human"
    assert t3 not in rows


async def test_epic_whose_only_human_waiter_has_no_question_has_no_label(repo):
    e = await mk_epic(repo, key="DEMO-E1")
    t = await mk_task(repo, epic_id=e, summary="stale", waiting_on="human:owner")
    await mk_item(repo, "owner/app#1", e, "todo", source="github-issues", waiting_on="agent:hermes", task_id=t)
    [card] = col(await reads.board(repo, now=NOW), "todo")["cards"]
    assert "blocked_needs_input" not in card["flags"] and "needs_input" not in card
    ed = await reads.epic_detail(repo, key="DEMO-E1", now=NOW)
    assert "blocked_needs_input" not in ed["epic"]["flags"] and "needs_input" not in ed["epic"]


# --- a question already answered in Loopboard leaves the label at once, as it leaves Needs you ---

def test_answered_question_is_no_ask_and_no_stale_wait():
    t = {**tk("APP-9", waiting="human:owner", question="Which plan?"), "reply_status": "answered"}
    d = derive_task(t, [])
    assert d.asks == [] and "blocked_needs_input" not in d.flags and d.stale_wait is False


async def test_question_answered_in_loopboard_drops_from_the_label(repo):
    from tests.test_reads_decisions import mk_decision
    e = await mk_epic(repo, key="DEMO-E1")
    t = await mk_task(repo, epic_id=e, summary="plan", waiting_on="human:owner")
    await repo.execute("update tasks set question = 'Which plan?', reply_code = 'D-7' where id = ?", (t,))
    await mk_decision(repo, "D-7", task_id=t)
    [card] = col(await reads.board(repo, now=NOW), "todo")["cards"]
    assert [a["text"] for a in card["needs_input"]] == ["Which plan?"]
    await repo.execute("update decisions set status = 'answered' where reply_code = 'D-7'")
    [card] = col(await reads.board(repo, now=NOW), "todo")["cards"]
    assert "blocked_needs_input" not in card["flags"] and "needs_input" not in card
