"""A scheduled wait (GitHub issue #7): what a task waits on and its next wake, from the `wait_*` its Orca and Kanban
links carry, and the stalled rules that follow from it (`waits.task_wait`, `waits.wake_stalled`, used by
`task_stalled`, `epic_stalled` and `item_stalled`)."""
from loopboard import reads
from loopboard.derive import derive_epic, derive_task
from loopboard.stall import epic_stalled, item_stalled, task_stalled
from loopboard.waits import WAKE_GRACE_SECONDS, task_wait, wake_stalled
from tests.test_reads import NOW, mk_item, mk_task
from tests.screen import as_before

H = 3600
D = 86400


def link(*, until=None, known=True, event=None, source="orca", cat="in_progress", waiting_on="source:orca",
         note="Your restart of the gateway", age_h=100, id_=1, filing="standalone"):
    return {"id": id_, "source": source, "status_category": cat, "waiting_on": waiting_on, "owner": "agent:bot",
            "next_step": note, "last_activity_at": NOW - int(age_h * H), "filing": "standalone" if filing is None
            else filing, "merged_at": None, "live_at": None, "blocked_reason": None,
            "wait_known": 1 if known else None, "wait_until": until, "wait_event": event}


def task(age_h=100, status="in_progress"):
    return {"id": 1, "status": status, "waiting_on": "source:orca", "done_confirmed_at": None,
            "last_activity_at": NOW - int(age_h * H)}


def t_stalled(t, items, th=None):
    return task_stalled(t, items, derive_task(t, items), NOW, th or {"orca": 72})


# --- the task's wait ---

def test_a_future_wake_is_booked():
    assert task_wait([link(until=NOW + 2 * H, event="checks of #12")], NOW) == {
        "what": "Your restart of the gateway", "until": NOW + 2 * H, "event": "checks of #12", "state": "booked", "agent": "bot"}


def test_the_nearest_future_wake_wins():
    items = [link(until=NOW + D, id_=1, note="far"), link(until=NOW + H, id_=2, note="near"),
             link(until=NOW - 5 * H, id_=3, note="past")]
    w = task_wait(items, NOW)
    assert (w["what"], w["until"], w["state"]) == ("near", NOW + H, "booked")


def test_a_wake_just_past_is_due_and_then_overdue():
    assert task_wait([link(until=NOW - H)], NOW)["state"] == "due"
    assert task_wait([link(until=NOW - WAKE_GRACE_SECONDS)], NOW)["state"] == "due"
    w = task_wait([link(until=NOW - WAKE_GRACE_SECONDS - 1)], NOW)
    assert (w["state"], w["until"], w["event"]) == ("overdue", NOW - WAKE_GRACE_SECONDS - 1, None)


def test_activity_after_a_past_wake_means_nothing_is_scheduled():
    """The wake did its job (the agent moved the item after it) and booked none since: today's clock applies."""
    w = task_wait([link(until=NOW - 5 * H, age_h=1)], NOW)
    assert w == {"what": "Your restart of the gateway", "until": None, "event": None, "state": "none", "agent": "bot"}


def test_nothing_booked():
    assert task_wait([link(until=None)], NOW)["state"] == "none"


def test_no_wait_without_a_known_source_wait():
    # the connector never said (send_wait off, a GitHub PR): nothing, the task reads as before
    assert task_wait([link(until=NOW + H, known=False)], NOW) is None
    # waiting on the agent or the owner is not a scheduled wait
    assert task_wait([link(until=NOW + H, waiting_on="agent:bot")], NOW) is None
    assert task_wait([link(until=NOW + H, waiting_on="human:owner")], NOW) is None
    # closed or ignored links do not count
    assert task_wait([link(until=NOW + H, cat="done", waiting_on=None)], NOW) is None
    assert task_wait([link(until=NOW + H, filing="ignored")], NOW) is None
    assert task_wait([], NOW) is None


def test_a_running_agent_hides_the_wait():
    """An Orca item set to Waiting while one of its workers runs is the agent's own work: no wait label."""
    worker = link(known=False, waiting_on="agent:bot", id_=2, age_h=0)
    assert task_wait([link(until=NOW + H), worker], NOW) is None
    idle = {**worker, "beat_at": NOW - 60, "beat_idle": 1}
    assert task_wait([link(until=NOW + H), idle], NOW)["state"] == "booked"


def test_kanban_card_without_a_note_reads_scheduled():
    card = link(source="kanban", waiting_on="source:kanban", cat="todo", note=None, until=NOW + H)
    assert task_wait([card], NOW)["what"] == "scheduled"
    assert task_wait([link(note="  ", until=NOW + H)], NOW)["what"] == "a scheduled check"


# --- the links line ---

def test_a_link_with_a_known_wait_reads_waiting_not_running():
    from loopboard.reads import links_summary
    from loopboard.status import link_words
    waiting = link(until=NOW + H, id_=1)
    assert as_before(links_summary([waiting])) == {"orca": {"count": 1, "state": "waiting"}}
    assert link_words({**waiting, "external_id": "bot#7"}) == "Orca item waiting"
    # nothing booked is still a known wait: waiting, not running
    assert links_summary([link(until=None)])["orca"]["state"] == "waiting"
    card = link(source="kanban", waiting_on="source:kanban", until=NOW + H)
    assert as_before(links_summary([card])) == {"kanban": {"count": 1, "state": "waiting"}}
    # no wait reported (send_wait off), or the item waits on its agent: running, as today
    assert links_summary([link(until=NOW + H, known=False)])["orca"]["state"] == "running"
    assert link_words({**link(known=False), "external_id": "bot#7"}) == "Orca item running"
    assert links_summary([link(until=NOW + H, waiting_on="agent:bot")])["orca"]["state"] == "running"
    # a running worker beside the waiting item: the more advanced state, running, wins, and leads the line
    worker = link(known=False, waiting_on="agent:bot", id_=2)
    assert as_before(links_summary([waiting, worker])) == {"orca": {"count": 2, "state": "running", "states": [
        {"state": "running", "count": 1}, {"state": "waiting", "count": 1}]}}
    # a closed link never reads waiting
    assert links_summary([link(until=NOW + H, cat="done", waiting_on=None)])["orca"]["state"] == "done"


# --- the stalled rules ---

def test_wake_stalled():
    assert wake_stalled([link(until=NOW + H)], NOW) is False
    assert wake_stalled([link(until=NOW - H)], NOW) is False
    assert wake_stalled([link(until=NOW - 3 * H)], NOW) is True
    assert wake_stalled([link(until=None)], NOW) is None
    assert wake_stalled([link(until=NOW - 5 * H, age_h=1)], NOW) is None
    assert wake_stalled([link(until=NOW + H, known=False)], NOW) is None


def test_task_with_a_future_wake_never_stalls():
    # 100 h idle is past the 72 h clock, but a check is booked
    assert t_stalled(task(), [link(until=NOW + 30 * D)]) is False
    assert t_stalled(task(), [link(until=None)]) is True
    assert t_stalled(task(), [link(until=NOW + 30 * D, known=False)]) is True


def test_task_stalls_when_a_check_is_overdue_with_no_activity_since():
    # 10 h idle is well inside the 72 h clock, but the booked check passed 3 h ago and nothing moved since
    assert t_stalled(task(age_h=10), [link(until=NOW - 3 * H, age_h=10)]) is True
    assert t_stalled(task(age_h=10), [link(until=NOW - H, age_h=10)]) is False
    # the agent moved the item after the wake: today's clock
    assert t_stalled(task(age_h=10), [link(until=NOW - 3 * H, age_h=2)]) is False


def test_item_stalled_follows_its_wake():
    assert item_stalled(link(until=NOW + H), NOW, {"orca": 72}) is False
    assert item_stalled(link(until=None), NOW, {"orca": 72}) is True
    assert item_stalled(link(until=NOW - 3 * H, age_h=10), NOW, {"orca": 72}) is True


def test_epic_stalled_follows_its_open_items_wakes():
    epic = {"manual_column": "todo", "stage": "build", "waiting_on": None, "done_confirmed_at": None,
            "done_at": None, "last_activity_at": NOW - 100 * H}

    def stalled(items):
        rows = [{"task": task(), "derived": derive_task(task(), [i]), "items": [i]} for i in items]
        d = derive_epic(epic, [r["derived"] for r in rows], NOW)
        return epic_stalled(epic, items, rows, d, NOW, {"orca": 72})

    assert stalled([link(until=NOW + D)]) is False
    assert stalled([link(until=None)]) is True
    assert stalled([link(until=NOW - 3 * H, age_h=10)]) is True


# --- the task views ---

async def test_task_views_carry_the_wait(repo):
    tid = await mk_task(repo, status="in_progress", waiting_on="source:orca", last=NOW - 100 * H)
    iid = await mk_item(repo, "bot#1", source="orca", filing="standalone", waiting_on="source:orca",
                        task_id=tid, last=NOW - 100 * H)
    await repo.execute("update items set next_step = 'Quiet week runs', wait_known = 1, wait_until = ?, "
                       "wait_event = null where id = ?", (NOW + 5 * D, iid))
    (row,) = await reads.load_tasks(repo)
    v = reads._view(row, NOW, {"orca": 72})
    assert v["wait"] == {"what": "Quiet week runs", "until": NOW + 5 * D, "event": None, "state": "booked"}
    assert v["stalled"] is False


async def test_task_views_without_a_wait_have_no_key(repo):
    tid = await mk_task(repo, status="in_progress")
    await mk_item(repo, "k1", task_id=tid, filing="standalone")
    (row,) = await reads.load_tasks(repo)
    assert "wait" not in reads._view(row, NOW, {})


async def test_stalled_list_says_when_the_check_was_due(repo):
    tid = await mk_task(repo, status="in_progress", waiting_on="source:orca", last=NOW - 10 * H)
    iid = await mk_item(repo, "bot#2", source="orca", filing="standalone", waiting_on="source:orca",
                        task_id=tid, last=NOW - 10 * H)
    await repo.execute("update items set wait_known = 1, wait_until = ? where id = ?", (NOW - 3 * H, iid))
    rows = [r for r in await reads.stalled(repo, now=NOW) if r["kind"] == "task"]
    assert [(r["ref"], r.get("check_due_at")) for r in rows] == [("DEMO-1", NOW - 3 * H)]

