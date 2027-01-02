import pytest

from loopboard.derive import TaskDerived, derive_epic, derive_task, effective_category
from loopboard.model import DAY

NOW = 1_800_000_000


def it(cat, *, merged=None, live=None, waiting="agent:hermes", blocked=None, filing="epic"):
    return {"source": "kanban", "external_id": "t_1", "status_category": cat, "filing": filing, "merged_at": merged, "live_at": live,
            "waiting_on": waiting, "blocked_reason": blocked}


def tk(status="todo", *, waiting="agent:hermes", confirmed=None):
    return {"id": 1, "status": status, "waiting_on": waiting, "done_confirmed_at": confirmed}


def ep(manual="todo", *, stage="build", waiting=None, confirmed=None, done_at=None):
    return {"manual_column": manual, "stage": stage, "waiting_on": waiting,
            "done_confirmed_at": confirmed, "done_at": done_at}


def one_task_per_item(items):
    # as the 0002 backfill does: an item canceled at its source gives a canceled task
    return [derive_task(tk("canceled" if i["status_category"] == "canceled" else "todo",
                           waiting=i["waiting_on"]), [i]) for i in items]


# --- derive_task: one test per lifecycle line of the spec ---

def test_task_in_progress_when_any_link_running():
    d = derive_task(tk(), [it("in_progress"), it("review"), it("done")])
    assert (d.status, d.reason) == ("in_progress", "In progress: a linked item is running")
    assert (d.linked, d.links_done, d.links_total) == (True, 1, 3)


def test_task_review_when_link_in_review():
    d = derive_task(tk(), [it("review"), it("done")])
    assert (d.status, d.flags, d.reason) == ("review", [], "Review: a linked item is in review")


def test_task_review_when_link_merged_not_live():
    d = derive_task(tk(), [it("review", merged=1)])
    assert d.status == "review"
    assert "merged_not_live" in d.flags
    assert d.reason == "Review: a linked PR is merged but not live yet"


def test_task_done_when_merged_pr_is_live():
    d = derive_task(tk(), [it("review", merged=1, live=2)])
    assert (d.status, d.reason) == ("done", "Done: every linked item is done")


def test_task_done_when_kanban_card_done():
    d = derive_task(tk(), [it("done")])
    assert (d.status, d.flags, d.reason) == ("done", [], "Done: every linked item is done")
    assert (d.links_done, d.links_total) == (1, 1)


def test_task_blocked_only_is_in_progress_with_flag():
    d = derive_task(tk(), [it("blocked", blocked="needs_input", waiting="human:owner"), it("todo")])
    assert d.status == "in_progress"
    # Blocked only on his input: one "needs you" label, not "blocked" beside it (issue #35).
    assert d.flags == ["blocked_needs_input"]
    assert d.reason == "In progress: a linked item waits on you"


def test_blocked_link_flags_a_running_task():
    d = derive_task(tk(), [it("blocked"), it("in_progress")])
    assert (d.status, d.flags) == ("in_progress", ["blocked"])


def test_task_todo_when_links_not_started():
    d = derive_task(tk("done", confirmed=5), [it("backlog"), it("todo"), it("done")])
    assert (d.status, d.reason) == ("todo", "Todo: some linked items are done, but the rest haven't started")
    assert derive_task(tk(), [it("backlog"), it("todo")]).reason == "Todo: linked items haven't started"


def test_task_all_links_canceled_falls_back_to_manual():
    d = derive_task(tk("in_progress"), [it("canceled"), it("in_progress", filing="ignored")])
    assert (d.status, d.reason, d.linked) == ("in_progress", "Moved by hand", False)
    assert (d.links_done, d.links_total) == (0, 0)


def test_auto_task_with_all_links_canceled_is_canceled():
    auto = {**tk("todo"), "origin_item_id": 5}
    d = derive_task(auto, [it("canceled"), it("canceled")])
    assert (d.status, d.reason) == ("canceled", "Its work was closed at the source.")
    d = derive_task(auto, [it("canceled"), it("review")])
    assert d.status == "review"
    d = derive_task(auto, [it("canceled"), it("in_progress", filing="ignored")])
    assert d.status == "canceled"
    stored = {**tk("canceled"), "origin_item_id": 5}
    d = derive_task(stored, [it("canceled")])
    assert (d.status, d.reason) == ("canceled", "Its work was closed at the source.")


def closed(status="todo", **kw):
    """An auto-task whose only linked item was closed at the source (an issue closed as not planned)."""
    return derive_task({**tk(status, **kw), "origin_item_id": 5}, [it("canceled")])


def test_task_closed_at_the_source_no_longer_counts_in_its_epic():
    done = derive_task(tk("done", confirmed=1), [])
    for t in (closed(), closed("in_progress"), closed("done"), closed("done", confirmed=1), closed("canceled")):
        assert (t.status, t.closed_at_source) == ("canceled", True)
        d = derive_epic(ep(), [done, t], NOW)
        assert (d.board_column, d.done, d.total, d.flags) == ("done", 1, 1, [])


def test_task_closed_at_the_source_leaves_an_open_task_to_hold_its_epic():
    d = derive_epic(ep(), [derive_task(tk("done", confirmed=1), []), closed(), derive_task(tk(), [])], NOW)
    assert (d.board_column, d.done, d.total) == ("in_progress", 1, 2)  # one finished, one to do: started (#69)


def test_epic_with_only_tasks_closed_at_the_source_is_not_done():
    d = derive_epic(ep("backlog"), [closed(), closed()], NOW)
    assert (d.board_column, d.done, d.total) == ("backlog", 0, 0)


def test_only_a_close_at_the_source_marks_a_task_so():
    merged = derive_task({**tk("canceled"), "origin_item_id": 5}, [it("canceled")], merged_into_key="DEMO-7")
    for t in (derive_task(tk("canceled"), []), merged, derive_task(tk(), [it("canceled")]), derive_task(tk(), [])):
        assert t.closed_at_source is False


def test_task_without_links_uses_manual_status():
    for s in ("todo", "in_progress", "review"):
        assert derive_task(tk(s), []).status == s
    assert derive_task(tk(), []).reason == "Moved by hand"


def test_task_manual_done_unconfirmed_is_review_awaiting_confirmation():
    d = derive_task(tk("done"), [])
    assert (d.status, d.flags) == ("review", ["awaiting_confirmation"])
    assert d.reason == "Done by an agent; waiting for a human to confirm"


def test_task_manual_done_confirmed_is_done():
    d = derive_task(tk("done", confirmed=5), [])
    assert (d.status, d.flags, d.reason) == ("done", [], "Moved by hand")


def test_canceled_wins_over_links():
    d = derive_task(tk("canceled"), [it("in_progress")])
    assert (d.status, d.reason, d.flags) == ("canceled", "Canceled", [])
    m = derive_task(tk("canceled"), [], merged_into_key="DEMO-7")
    assert m.reason == "Merged into DEMO-7"


# --- derive_epic over tasks ---

def td(status, flags=(), waiting="agent:a"):
    return TaskDerived(status=status, flags=list(flags), reason="", linked=False, links_done=0,
                       links_total=0, waiting_on=waiting)


def test_epic_column_from_tasks():
    d = derive_epic(ep(), [td("review"), td("done")], NOW)
    assert d.board_column == "review"
    assert (d.done, d.total) == (1, 2)
    assert d.review_owner == "agent"


def test_epic_review_owner_human_when_task_waits_on_human_or_awaits_confirmation():
    assert derive_epic(ep(), [td("review", waiting="human:owner")], NOW).review_owner == "human"
    d = derive_epic(ep(), [td("review", ["awaiting_confirmation"])], NOW)
    assert d.review_owner == "human" and "awaiting_confirmation" in d.flags


def test_epic_done_when_all_tasks_done_without_code():
    d = derive_epic(ep(), [td("done"), td("done"), td("canceled")], NOW)
    assert (d.board_column, d.done, d.total) == ("done", 2, 2)


def test_epic_no_tasks_confirmed_is_done():
    assert derive_epic(ep(confirmed=5), [], NOW).board_column == "done"
    assert derive_epic(ep("backlog"), [], NOW).board_column == "backlog"
    assert derive_epic(ep(confirmed=5), [td("canceled")], NOW).board_column == "done"


@pytest.mark.parametrize("stats,column", [
    (("review", "todo"), "in_progress"),
    (("review", "todo", "done"), "in_progress"),
    (("review", "review", "todo", "canceled"), "in_progress"),
    (("review", "in_progress"), "in_progress"),
    (("review", "done"), "review"),
    (("review", "canceled"), "review"),
    (("todo", "done"), "backlog"),  # nothing running or in review, and parked by hand: it stays parked
], ids=lambda v: v if isinstance(v, str) else "+".join(v))
def test_epic_is_in_review_only_when_every_open_task_is(stats, column):
    """loopboard#69: one task still to do makes an epic with a task in review In progress."""
    d = derive_epic(ep("backlog"), [td(s) for s in stats], NOW)
    assert d.board_column == column
    assert d.review_owner == ("agent" if column == "review" else None)


@pytest.mark.parametrize("manual,stats,column", [
    ("todo", ("todo", "done"), "in_progress"),  # started, nobody working on it
    ("todo", ("todo", "todo"), "todo"),
    ("todo", ("todo", "canceled"), "todo"),  # a canceled task is no start
    ("backlog", ("todo", "done"), "backlog"),  # parked by hand
    ("todo", ("done", "done"), "done"),
], ids=lambda v: v if isinstance(v, str) else "+".join(v))
def test_a_started_epic_is_in_progress_even_with_nobody_working(manual, stats, column):
    assert derive_epic(ep(manual), [td(s) for s in stats], NOW).board_column == column


def test_an_answered_question_is_not_started_work():
    """Only questions are done and a task is still to do: nobody has started, so the epic stays in To do."""
    ask = {**it("done"), "source": "hermes-asks"}
    assert derive_epic(ep(), one_task_per_item([ask, it("todo")]), NOW).board_column == "todo"
    assert derive_epic(ep(), one_task_per_item([ask, it("todo"), it("done")]), NOW).board_column == "in_progress"
    # the question sits on a task with finished work of its own: that work counts
    both = derive_task(tk(), [ask, it("done")])
    assert derive_epic(ep(), [both, td("todo")], NOW).board_column == "in_progress"


def test_a_started_epic_nobody_works_on_still_awaits_his_approval():
    e = ep("todo", stage="spec", waiting="human:owner")
    assert "awaiting_approval" in derive_epic(e, [td("todo"), td("done")], NOW).flags
    assert "awaiting_approval" not in derive_epic(e, [td("todo"), td("in_progress")], NOW).flags


def test_an_open_question_keeps_an_epic_out_of_review():
    """A question to the owner is open work: its task (only an ask behind it) is still to do until he answers."""
    ask = {**it("todo", waiting="human:owner"), "source": "hermes-asks"}
    tasks = lambda i: one_task_per_item([it("review"), it("done"), i])  # noqa: E731
    assert derive_epic(ep(), tasks(ask), NOW).board_column == "in_progress"
    assert derive_epic(ep(), tasks({**ask, "status_category": "done"}), NOW).board_column == "review"


def test_epic_flags_are_union_of_task_flags():
    d = derive_epic(ep(), [td("in_progress", ["blocked"]), td("review", ["merged_not_live"]),
                           td("in_progress", ["blocked", "blocked_needs_input"])], NOW)
    assert d.board_column == "in_progress"
    assert d.flags == ["blocked", "merged_not_live", "blocked_needs_input"]


def test_epic_todo_tasks_keep_manual_column():
    assert derive_epic(ep("backlog"), [td("todo"), td("done")], NOW).board_column == "backlog"


# Old item-based expectations, now fed one task per item.
CASES = [
    ("running", ep(), [it("in_progress")], "in_progress", [], None),
    ("running beats review", ep(), [it("in_progress"), it("review")], "in_progress", [], None),
    ("review agent", ep(), [it("review")], "review", [], "agent"),
    ("review human", ep(), [it("review", waiting="human:owner")], "review", [], "human"),
    ("merged not live", ep(), [it("review", merged=1, waiting="human:owner")], "review",
     ["merged_not_live"], "human"),
    ("merged and live", ep(), [it("review", merged=1, live=2)], "done", [], None),
    ("all done with code", ep(), [it("done", merged=1, live=2), it("done")], "done", [], None),
    ("done no code", ep(), [it("done")], "done", [], None),
    ("done merged not live", ep(), [it("done", merged=1)], "done", ["merged_not_live"], None),
    ("done confirmed", ep(confirmed=5), [it("done")], "done", [], None),
    ("empty todo", ep("todo"), [], "todo", [], None),
    ("empty backlog", ep("backlog"), [], "backlog", [], None),
    ("canceled", ep("canceled"), [], "canceled", [], None),
    ("done plus canceled", ep(), [it("done", merged=1, live=2), it("canceled")], "done", [], None),
    ("blocked", ep(), [it("blocked")], "in_progress", ["blocked"], None),
    ("blocked needs input", ep(), [it("blocked", blocked="needs_input", waiting="human:owner")], "in_progress",
     ["blocked_needs_input"], None),
    ("awaiting approval", ep("todo", stage="spec", waiting="human:owner"), [], "todo",
     ["awaiting_approval"], None),
]


@pytest.mark.parametrize("name,epic,items,column,flags,owner", CASES, ids=[c[0] for c in CASES])
def test_derive_table(name, epic, items, column, flags, owner):
    d = derive_epic(epic, one_task_per_item(items), NOW)
    assert d.board_column == column
    assert set(flags) <= set(d.flags)
    if not flags:
        assert d.flags == []
    assert d.review_owner == owner
    if column == "canceled":
        assert d.hidden is True


def test_progress_counts_done_over_non_canceled():
    d = derive_epic(ep(), one_task_per_item([it("done", merged=1, live=2), it("todo")])
                    + [td("canceled")], NOW)
    assert (d.done, d.total) == (1, 2)


def test_effective_category_needs_live_for_done():
    assert effective_category(it("review", merged=1)) == "review"
    assert effective_category(it("review", merged=1, live=2)) == "done"


def test_done_hidden_only_after_seven_days():
    tasks = one_task_per_item([it("done", merged=1, live=2)])
    assert derive_epic(ep(done_at=NOW - 7 * DAY), tasks, NOW).hidden is False
    assert derive_epic(ep(done_at=NOW - 7 * DAY - 1), tasks, NOW).hidden is True
