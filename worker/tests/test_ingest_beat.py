"""Slice 4 (the heartbeat): an item carries the agent's last beat, `beat_at` and a short `beat_note`
(docs/design-task-page-f.md § The heartbeat marker). The beat is the record of a run's liveness, not an event:
a beat that moves writes no activity row."""
from loopboard.model import parse_ts
from tests.test_auth import add_token
from tests.test_ingest import NOW, T1, T2, CountingD1, events, item, mk_epic, post, row, setup

B1 = "2026-11-12T09:30:00+07:00"
B2 = "2026-11-12T09:58:00+07:00"


def running(**over):
    return item(status_category="in_progress", waiting_on="agent:bot", owner="agent:bot", **over)


async def test_ingest_stores_beat(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    r = await post(client_for, app, t, [running(beat_at=B1, beat_note="  rendering run A  ")])
    assert r.status_code == 200, r.text
    got = await row(repo)
    assert (got["beat_at"], got["beat_note"]) == (parse_ts(B1), "rendering run A")
    (e,) = await events(repo)
    assert "beat_at" not in e["payload"] and "beat_note" not in e["payload"]


async def test_newer_beat_updates_without_an_event(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [running(beat_at=B1, beat_note="first")])
    r = await post(client_for, app, t, [running(beat_at=B2)])
    assert r.status_code == 200 and r.json()["updated"] == 1
    got = await row(repo)
    assert (got["beat_at"], got["beat_note"]) == (parse_ts(B2), None)
    assert [e["kind"] for e in await events(repo)] == ["item.created"]


async def test_older_beat_never_replaces_a_newer_one(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [running(beat_at=B2, beat_note="newer")])
    await post(client_for, app, t, [running(beat_at=B1, beat_note="older")])
    got = await row(repo)
    assert (got["beat_at"], got["beat_note"]) == (parse_ts(B2), "newer")


async def test_ingest_keeps_last_beat_when_run_ends(make_app, client_for):
    """The run's last beat stays when it ends: the marker's `Not working` note reads `last beat <time>` from it,
    and a payload with no beat (the connector sends beats for running work only) never erases one."""
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [running(beat_at=B1, beat_note="gates running")])
    r = await post(client_for, app, t, [item(status_category="done", waiting_on=None, last_activity_at=T2)])
    assert r.status_code == 200 and r.json()["updated"] == 1
    got = await row(repo)
    assert (got["status_category"], got["beat_at"], got["beat_note"]) == ("done", parse_ts(B1), "gates running")


async def test_beat_note_capped_at_120(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    assert (await post(client_for, app, t, [running(beat_at=B1, beat_note="x" * 121)])).status_code == 422
    assert (await post(client_for, app, t, [running(beat_at=B1, beat_note="x" * 120)])).status_code == 200
    assert (await row(repo))["beat_note"] == "x" * 120
    await post(client_for, app, t, [running(beat_at=B2, beat_note="   ")])
    assert (await row(repo))["beat_note"] is None


async def test_beat_note_needs_beat_at(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    assert (await post(client_for, app, t, [running(beat_note="alone")])).status_code == 422


async def test_beat_must_be_a_timestamp_and_not_far_ahead(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    assert (await post(client_for, app, t, [running(beat_at="2026-11-12T09:30:00")])).status_code == 422
    r = await post(client_for, app, t, [running(beat_at="2027-06-01T00:00:00Z")])
    assert r.status_code == 422 and "beat_at" in r.text
    assert await row(repo) is None


async def test_ingest_budget_with_beats(client_for):
    """The 100-item cap (≤ 10 D1 calls) holds with every item beating, created and then updated: the payload of
    test_ingest.test_100_item_ingest_uses_bounded_d1_calls plus a beat on each item."""
    from loopboard.app import build_app
    from loopboard.db import Repo
    from tests.fakes.d1 import FakeD1

    db = FakeD1()
    db.apply_migrations()
    repo = Repo(db)
    app = build_app(db=db, clock=lambda: NOW)
    t = await add_token(repo, name="bot", scopes="ingest", source="kanban")
    await mk_epic(repo)
    await mk_epic(repo, "DEMO-E2")
    items = [item(external_id=f"i{n}", project_key="DEMO", beat_at=B1, beat_note=f"note {n}",
                  **({"epic_key": f"DEMO-E{1 + n % 2}"} if n % 3 == 0 else {})) for n in range(100)]
    counter = CountingD1(db)
    r = await post(client_for, app, t, items)
    assert r.status_code == 200 and r.json()["created"] == 100
    assert counter.calls <= 10, counter.calls

    counter.calls = 0
    r = await post(client_for, app, t, [dict(x, beat_at=B2) for x in items])
    assert r.json()["updated"] == 100
    assert counter.calls <= 10, counter.calls
    assert (await repo.first("select count(*) as n from items where beat_at = ?", (parse_ts(B2),)))["n"] == 100
    assert len(await events(repo)) == 100  # the created events only: a beat writes no event
