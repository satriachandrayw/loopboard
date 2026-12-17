"""A scheduled wait (GitHub issue #7): an item that waits on its source carries its next wake, `wait.until`, and
what wakes it, `wait.event` (the Orca and Kanban connectors, with `send_wait = true`). Like the beat it is the
source's live state, not an event: it writes no activity row, and a payload without `wait` clears a stored one."""
from loopboard.model import parse_ts
from tests.test_ingest import T1, T2, events, item, post, row, setup

W1 = "2026-11-12T23:30:00+07:00"
W2 = "2026-11-13T09:00:00+07:00"


def waiting(**over):
    return item(status_category="in_progress", waiting_on="source:orca", owner="agent:bot",
                next_step="Your restart of the gateway", **over)


async def test_ingest_stores_the_wake_without_an_event(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    r = await post(client_for, app, t, [waiting(wait={"until": W1, "event": "  checks of #459  "})])
    assert r.status_code == 200, r.text
    got = await row(repo)
    assert (got["wait_known"], got["wait_until"], got["wait_event"]) == (1, parse_ts(W1), "checks of #459")
    (e,) = await events(repo)
    assert not {"wait", "wait_known", "wait_until", "wait_event"} & set(e["payload"])


async def test_nothing_booked_is_known_and_empty(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    assert (await post(client_for, app, t, [waiting(wait={})])).status_code == 200
    got = await row(repo)
    assert (got["wait_known"], got["wait_until"], got["wait_event"]) == (1, None, None)


async def test_a_new_wake_replaces_the_old_without_an_event(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [waiting(wait={"until": W1, "event": "checks of #459"})])
    r = await post(client_for, app, t, [waiting(wait={"until": W2})])
    assert r.status_code == 200 and r.json()["updated"] == 1
    got = await row(repo)
    assert (got["wait_until"], got["wait_event"]) == (parse_ts(W2), None)
    assert [e["kind"] for e in await events(repo)] == ["item.created"]


async def test_a_payload_without_wait_clears_it(make_app, client_for):
    """The wait is live state: the connector says it afresh on every sync, so one that no longer sends it (the
    item stopped waiting, or `send_wait` was switched off) leaves nothing stale behind."""
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [waiting(wait={"until": W1})])
    await post(client_for, app, t, [waiting(last_activity_at=T2)])
    got = await row(repo)
    assert (got["wait_known"], got["wait_until"], got["wait_event"]) == (None, None, None)


async def test_items_that_never_send_wait_are_untouched(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [item()])
    r = await post(client_for, app, t, [item()])
    assert r.status_code == 200 and r.json()["updated"] == 0
    assert (await row(repo))["wait_known"] is None


async def test_wait_is_validated(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    for bad in ({"until": "tomorrow"}, {"until": "2026-11-12T23:30:00"}, {"event": "x" * 81}, {"prompt": "y"}):
        assert (await post(client_for, app, t, [waiting(wait=bad)])).status_code == 422, bad
    assert (await post(client_for, app, t, [waiting(wait={"event": "x" * 80, "until": None})])).status_code == 200
    assert (await row(repo))["wait_event"] == "x" * 80
    await post(client_for, app, t, [waiting(wait={"event": "   "}, last_activity_at=T1)])
    assert (await row(repo))["wait_event"] is None
