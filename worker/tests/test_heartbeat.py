"""Slice 4 (the heartbeat): the task's agent state from the beats its Kanban and Orca links carry
(docs/design-task-page-f.md § The heartbeat marker). One rule, `agent_state`, in one place."""
import re
from pathlib import Path

from loopboard import reads
from loopboard.heartbeat import BEAT_FRESH_SECONDS, agent_state
from tests.test_reads import NOW, mk_item, mk_task

H = 3600


def link(source="kanban", cat="in_progress", waiting_on="agent:bot", owner=None, beat_at=None, note=None,
         last=NOW - 10, filing="standalone"):
    return {"source": source, "status_category": cat, "waiting_on": waiting_on, "owner": owner,
            "beat_at": beat_at, "beat_note": note, "last_activity_at": last, "filing": filing}


def test_working_quiet_not_working_none():
    # no agent link at all, or agent links that never beat: no state (the page keeps its links-only marker)
    assert agent_state([link(source="github", beat_at=NOW)], NOW) is None
    assert agent_state([link()], NOW) is None
    # an active run that beat 2 minutes ago
    assert agent_state([link(beat_at=NOW - 120, note="gates running")], NOW) == {
        "state": "working", "agent": "bot", "beat_at": NOW - 120, "note": "gates running"}
    # exactly at the threshold it still works; a second later it is quiet
    assert agent_state([link(beat_at=NOW - BEAT_FRESH_SECONDS)], NOW)["state"] == "working"
    assert agent_state([link(beat_at=NOW - 2 * H, note="old")], NOW) == {
        "state": "quiet", "agent": "bot", "beat_at": NOW - 2 * H}
    # an active run with no beat of its own, on a task whose other agent link beat: quiet, no beat
    done = link(cat="done", waiting_on=None, owner="agent:bot", beat_at=NOW - 5 * H)
    assert agent_state([done, link(waiting_on="agent:helper", last=NOW - 3 * H)], NOW) == {
        "state": "quiet", "agent": "helper", "beat_at": None}
    # no active run: not working, with the newest beat
    assert agent_state([done], NOW) == {"state": "not_working", "agent": "bot", "beat_at": NOW - 5 * H}


def test_paperclip_link_never_makes_working():
    clip = link(source="paperclip", beat_at=NOW - 60)
    assert agent_state([clip], NOW) is None
    stopped = link(cat="done", waiting_on=None, owner="agent:bot", beat_at=NOW - 3 * H)
    assert agent_state([clip, stopped], NOW)["state"] == "not_working"


def test_newest_beat_wins_across_two_runs():
    old = link(waiting_on="agent:first", beat_at=NOW - 3 * H, note="stale")
    new = link(waiting_on="agent:second", beat_at=NOW - 60, note="fresh")
    assert agent_state([old, new], NOW) == {"state": "working", "agent": "second", "beat_at": NOW - 60,
                                            "note": "fresh"}
    assert agent_state([new, old], NOW)["agent"] == "second"
    # both quiet: the newest beat and its agent
    a = link(waiting_on="agent:first", beat_at=NOW - 5 * H)
    b = link(waiting_on="agent:second", beat_at=NOW - 2 * H)
    assert agent_state([a, b], NOW) == {"state": "quiet", "agent": "second", "beat_at": NOW - 2 * H}


def test_a_parked_or_blocked_link_is_not_a_run():
    """An Orca item parked on a timer or another source (`waiting`, stored in_progress waiting on `source:orca`)
    and a card blocked on the owner are not active runs: they never read Quiet."""
    parked = link(source="orca", waiting_on="source:orca", owner="agent:bot", beat_at=NOW - 4 * H)
    assert agent_state([parked], NOW) == {"state": "not_working", "agent": "bot", "beat_at": NOW - 4 * H}
    asking = link(cat="blocked", waiting_on="human:owner", owner="agent:bot", beat_at=NOW - 4 * H)
    assert agent_state([asking], NOW)["state"] == "not_working"


def test_ignored_and_canceled_links_do_not_count():
    gone = link(cat="canceled", waiting_on=None, owner="agent:bot", beat_at=NOW - 60)
    ignored = link(beat_at=NOW - 60, filing="ignored")
    assert agent_state([gone], NOW) is None
    assert agent_state([ignored], NOW) is None


def test_an_idle_orca_worker_reads_not_working_not_quiet():
    """GitHub issue #26: an Orca worker that ended its turn and sits idle at its prompt (`beat_idle`, sent by the
    connector) is waiting for input, not silent: Not working with its last beat, never Quiet. Red Quiet stays for a
    worker that is gone (no fresh beat, not idle) or mid-step and silent for over an hour."""
    def orca(beat_at, idle=None, waiting_on="agent:helper"):
        return {**link(source="orca", waiting_on=waiting_on, beat_at=beat_at, note="Build #26"), "beat_idle": idle}
    # idle at the prompt for two hours: not working, last beat two hours ago (idle, #27)
    assert agent_state([orca(NOW - 2 * H, idle=1)], NOW) == {
        "state": "not_working", "agent": "helper", "beat_at": NOW - 2 * H, "idle": True}
    # idle a minute ago: still not working (it waits for input), never Working
    assert agent_state([orca(NOW - 60, idle=1)], NOW)["state"] == "not_working"
    # mid-step and silent for over an hour: quiet
    assert agent_state([orca(NOW - 2 * H)], NOW) == {"state": "quiet", "agent": "helper", "beat_at": NOW - 2 * H}
    # gone: the connector sends no beat and no idle flag, so the stored beat ages into quiet
    assert agent_state([orca(NOW - 90 * 60)], NOW)["state"] == "quiet"
    # working: a fresh beat, not idle
    assert agent_state([orca(NOW - 60)], NOW)["state"] == "working"
    # the Orca item and its worker dispatch are both links: both idle reads not working; one mid-step worker
    # still silent for over an hour reads quiet
    item = orca(NOW - 2 * H, idle=1)
    assert agent_state([item, orca(NOW - 2 * H, idle=1, waiting_on="agent:coder")], NOW)["state"] == "not_working"
    assert agent_state([item, orca(NOW - 3 * H, waiting_on="agent:coder")], NOW) == {
        "state": "quiet", "agent": "coder", "beat_at": NOW - 3 * H}


def test_not_working_says_idle_only_when_the_newest_run_waits_at_its_prompt():
    """GitHub issue #27: the task read tells the web whether the newest run is idle (one optional key, `idle: true`),
    so the note reads `<agent> idle · last beat <time>`; a run that ended keeps `<agent> stopped`, with no key."""
    def orca(beat_at, idle=None, cat="in_progress", waiting_on="agent:helper"):
        return {**link(source="orca", cat=cat, waiting_on=waiting_on, beat_at=beat_at), "beat_idle": idle}
    # idle: the newest beat is an Orca worker waiting at its prompt
    assert agent_state([orca(NOW - 2 * H, idle=1)], NOW) == {
        "state": "not_working", "agent": "helper", "beat_at": NOW - 2 * H, "idle": True}
    # the Orca item and its worker both idle: still idle, the newest beat named
    both = [orca(NOW - 3 * H, idle=1), orca(NOW - 2 * H, idle=1, waiting_on="agent:coder")]
    assert agent_state(both, NOW) == {"state": "not_working", "agent": "coder", "beat_at": NOW - 2 * H, "idle": True}
    # stopped: the run ended (done), no idle key, exactly as before
    done = link(cat="done", beat_at=NOW - 5 * H)
    assert agent_state([done], NOW) == {"state": "not_working", "agent": "bot", "beat_at": NOW - 5 * H}
    # a done record with a stale idle flag is stopped too: only an open run can wait at its prompt
    assert "idle" not in agent_state([orca(NOW - H, idle=1, cat="done")], NOW)
    # a newer beat from a run that ended wins over an older idle one: the note names it, and says stopped
    assert agent_state([orca(NOW - 3 * H, idle=1), done | {"beat_at": NOW - 2 * H}], NOW) == {
        "state": "not_working", "agent": "bot", "beat_at": NOW - 2 * H}
    # working and quiet never carry the key
    assert "idle" not in agent_state([orca(NOW - 60)], NOW)
    assert "idle" not in agent_state([orca(NOW - 2 * H)], NOW)
    # no beat at all: no agent state
    assert agent_state([orca(None)], NOW) is None


def test_kanban_runs_read_as_before():
    """Kanban never sends `beat_idle`: a stored row without it (null) reads exactly as before #26."""
    for beat_at, want in ((NOW - 120, "working"), (NOW - 2 * H, "quiet")):
        assert agent_state([{**link(beat_at=beat_at), "beat_idle": None}], NOW)["state"] == want
        assert agent_state([link(beat_at=beat_at)], NOW)["state"] == want


def test_web_and_worker_share_the_threshold():
    """web/src/brief.ts BEAT_FRESH_SECONDS mirrors heartbeat.BEAT_FRESH_SECONDS; the two must not drift."""
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "brief.ts").read_text()
    assert BEAT_FRESH_SECONDS == 3600
    assert int(re.search(r"export const BEAT_FRESH_SECONDS = ([0-9_]+)", ts).group(1).replace("_", "")) == \
        BEAT_FRESH_SECONDS


async def test_task_views_carry_agent_state_only_with_a_beat(repo):
    """With no beat stored (send_beat off), the task and board reads have no `agent_state` key, exactly as before
    the heartbeat; a stored beat adds it."""
    tid = await mk_task(repo, summary="beating", waiting_on="agent:bot")
    iid = await mk_item(repo, "t_1", task_id=tid, filing="standalone", waiting_on="agent:bot")
    detail = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    card = await reads.task_card(repo, key="DEMO-1", now=NOW)
    assert "agent_state" not in detail and "agent_state" not in card
    assert all("beat_at" not in lk and "beat_note" not in lk for lk in detail["links"])
    await repo.execute("update items set beat_at = ?, beat_note = 'rendering' where id = ?", (NOW - 120, iid))
    want = {"state": "working", "agent": "bot", "beat_at": NOW - 120, "note": "rendering"}
    assert (await reads.task_detail(repo, key="DEMO-1", now=NOW))["agent_state"] == want
    assert (await reads.task_card(repo, key="DEMO-1", now=NOW))["agent_state"] == want
    board = await reads.tasks_board(repo, project_key="DEMO", now=NOW)
    cards = [c for lane in board["lanes"] for col in lane["tasks"].values() for c in col]
    assert [c["agent_state"]["state"] for c in cards if c["key"] == "DEMO-1"] == ["working"]


async def test_task_page_reads_an_idle_worker_as_not_working(repo):
    """A stored `beat_idle` (#26) turns the task page's marker to Not working with the last beat; the links carry
    no beat columns."""
    tid = await mk_task(repo, summary="waiting at its prompt", waiting_on="agent:bot")
    iid = await mk_item(repo, "t_1", task_id=tid, filing="standalone", waiting_on="agent:bot")
    await repo.execute("update items set beat_at = ?, beat_note = 'Build #26', beat_idle = 1 where id = ?",
                       (NOW - 2 * H, iid))
    detail = await reads.task_detail(repo, key="DEMO-1", now=NOW)
    assert detail["agent_state"] == {"state": "not_working", "agent": "bot", "beat_at": NOW - 2 * H, "idle": True}
    assert all("beat_idle" not in lk for lk in detail["links"])
    await repo.execute("update items set beat_idle = null where id = ?", (iid,))
    assert (await reads.task_detail(repo, key="DEMO-1", now=NOW))["agent_state"]["state"] == "quiet"
