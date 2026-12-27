"""The links line leads with what is still open (GitHub issue #7, the owner's pick): a source whose links are in more
than one state lists each state with its count, open ones first (`states`), so a card whose item waits never reads
"done" above its Waiting line. `state` stays the most advanced state, for the readers of the old shape."""
from loopboard.reads import READ_ORDER, links_summary
from tests.test_reads import NOW
from tests.test_waits import H, link
from tests.screen import as_before


def finished(n, start=10):
    """`n` finished Orca workers, as a live Orca task carries them beside its item."""
    return [link(cat="done", waiting_on=None, known=False, id_=start + k) for k in range(n)]


def test_an_open_item_beside_finished_workers_leads_with_the_open_one():
    waiting = link(until=NOW + H, id_=1)
    assert as_before(links_summary([waiting, *finished(10)])) == {"orca": {
        "count": 11, "state": "done", "states": [{"state": "waiting", "count": 1}, {"state": "done", "count": 10}]}}


def test_running_leads_then_waiting_then_done():
    waiting = link(until=NOW + H, id_=1)
    worker = link(known=False, waiting_on="agent:bot", id_=2)
    s = links_summary([*finished(3), waiting, worker])["orca"]
    assert s["states"] == [{"state": "running", "count": 1}, {"state": "waiting", "count": 1},
                           {"state": "done", "count": 3}]
    assert s["count"] == 5


def test_a_source_in_one_state_keeps_todays_shape():
    assert as_before(links_summary(finished(4))) == {"orca": {"count": 4, "state": "done"}}
    assert as_before(links_summary([link(until=NOW + H)])) == {"orca": {"count": 1, "state": "waiting"}}


def test_each_source_is_read_on_its_own():
    pr_open = {**link(source="github", cat="review", waiting_on="human:owner", known=False, id_=3)}
    pr_merged = {**pr_open, "id": 4, "merged_at": NOW - H, "status_category": "done"}
    out = links_summary([link(until=NOW + H, id_=1), pr_open, pr_merged])
    assert as_before(out["orca"]) == {"count": 1, "state": "waiting"}
    assert out["github"]["states"] == [{"state": "open", "count": 1}, {"state": "merged", "count": 1}]


def needs_you(id_=1, who="human:owner"):
    """An Orca item set to Needs you: blocked, waiting on the owner."""
    return link(cat="blocked", waiting_on=who, known=False, id_=id_)


def test_a_blocked_link_that_waits_on_the_owner_reads_needs_you_and_leads_the_line():
    worker = link(known=False, waiting_on="agent:bot", id_=2)
    s = links_summary([needs_you(), worker, *finished(10)])["orca"]
    assert s["states"] == [{"state": "needs_you", "count": 1}, {"state": "running", "count": 1},
                           {"state": "done", "count": 10}]
    # `state` keeps its old meaning for older readers: the most advanced of the link states
    assert s["state"] == "done" and s["count"] == 12


def test_a_single_link_that_needs_you_says_so_and_keeps_state_blocked():
    assert as_before(links_summary([needs_you()])) == {"orca": {"count": 1, "state": "blocked",
                                                     "states": [{"state": "needs_you", "count": 1}]}}


def test_a_blocked_link_that_waits_on_anything_else_still_reads_blocked():
    for who in ("agent:bot", "source:orca", None):
        assert as_before(links_summary([needs_you(who=who)])) == {"orca": {"count": 1, "state": "blocked"}}
    s = links_summary([needs_you(who="agent:bot"), needs_you(id_=2)])["orca"]
    assert s["states"] == [{"state": "needs_you", "count": 1}, {"state": "blocked", "count": 1}]


def test_the_reading_order_puts_every_open_state_before_every_finished_one():
    assert set(READ_ORDER) == {"needs_you", "todo", "blocked", "open", "waiting", "running", "review", "merged",
                               "done", "live"}
    assert READ_ORDER[0] == "needs_you"
    assert READ_ORDER.index("running") < READ_ORDER.index("waiting") < READ_ORDER.index("done")
    assert max(READ_ORDER.index(s) for s in ("todo", "blocked", "open", "waiting", "running", "review")) \
        < min(READ_ORDER.index(s) for s in ("merged", "done", "live"))
