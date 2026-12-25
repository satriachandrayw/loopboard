"""What a person or an agent decides on the Sources page."""
import json

import pytest

from loopboard_gateway import admin, commands
from loopboard_gateway.pass_on import clean, pass_on
from loopboard_gateway.source import Refused
from tests.world import DAY, MINUTE


async def shown(world, name="desk"):
    return next(s for s in (await admin.overview(world.repo))["sources"] if s["name"] == name)


async def test_nothing_to_show(world):
    s = await shown(world)
    assert s == {"name": "desk", "label": "Desk", "every_minutes": 5, "switched_on": True, "waiting": 0, "waiting_since": None,
                 "set_aside_total": 0, "set_aside": []}


async def test_set_aside_is_shown_and_tried_again(world):
    await world.send(world.record("T-2", kind="question", title="Which colour?", question={"text": "Which?", "status": "open"}))
    s = await shown(world)
    [a] = s["set_aside"]
    assert (s["set_aside_total"], a["record"], a["title"], a["by"]) == (1, "T-2", "Which colour?", "board") and "question" in a["reason"]
    assert await admin.try_again(world.repo, "desk", a["id"], who="owner", now=world.clock()) == "waiting"
    await pass_on(world.repo, world.board, "desk", clock=world.clock, seconds=5)
    assert (await admin.state_of(world.repo, "desk", a["id"]))["state"] == "aside", "still not possible, so it is back"
    assert [r["what"] for r in world.gdb.rows("select what from actions")] == ["try_again"]


async def test_a_message_that_is_no_text_is_shown_and_stays(world):
    m = world.record("T-3", title="bad \x00 title")
    r, _ = await world.send(m, world.record("T-4"))
    assert r["status"] == "set_aside" and "U+0000" in r["reason"]
    [a] = (await shown(world))["set_aside"]
    assert await admin.try_again(world.repo, "desk", a["id"], who="owner", now=world.clock()) == "aside"
    assert world.items().keys() == {"T-4"}


async def test_try_again_of_one_the_gateway_could_not_read(world):
    m = world.record("T-9", state="later")
    await world.send(m)
    m["record"]["state"] = "todo"  # as if the gateway had learned the state since
    world.gdb._conn.execute("update messages set body = ? where id = ?", (json.dumps(m), m["id"]))
    assert await admin.try_again(world.repo, "desk", m["id"], who="owner", now=world.clock()) == "waiting"
    await pass_on(world.repo, world.board, "desk", clock=world.clock, seconds=5)
    assert world.items().keys() == {"T-9"}
    assert (await shown(world))["set_aside"] == []


async def test_try_again_never_puts_an_old_version_over_a_newer(world):
    world.board.fail_on = "T-1"
    await world.send(world.record(version=1, title="old"))
    for _ in range(6):
        await world.minute(ahead=6 * 60 * MINUTE + MINUTE)
    assert list(world.states().values()) == ["aside"]
    world.board.fail_on = None
    world.board.down = True
    await world.send(world.record(version=2, title="new"))
    aside = [i for i, s in world.states().items() if s == "aside"]
    if aside:
        await admin.try_again(world.repo, "desk", aside[0], who="owner", now=world.clock())
    world.board.down = False
    await world.minute()
    assert world.items()["T-1"]["title"] == "new" and set(world.states().values()) == {"used"}


async def test_try_again_twice_is_refused(world):
    await world.send(world.record())
    with pytest.raises(Refused, match="not set aside"):
        await admin.try_again(world.repo, "desk", "m1", who="owner", now=world.clock())


async def hold(world):
    await world.send(*[world.record(f"T-{n}") for n in range(10)])
    world.skew += 10 * MINUTE
    [r] = await world.send(world.listing({f"T-{n}": f"T-{n} at 1/todo" for n in range(5)}))
    assert r["held"] == 5 and r["closed"] == 0
    return (await shown(world))["held"]


async def test_let_a_held_listing_through(world):
    h = await hold(world)
    assert (h["records"], h["open_records"], h["ids"]) == (5, 10, [f"T-{n}" for n in range(5, 10)])
    await world.send(world.record("T-7", version=2))  # there after all
    assert await admin.held(world.repo, "desk", h["code"], "close", who="owner", now=world.clock()) == {"closed": 4}
    await pass_on(world.repo, world.board, "desk", clock=world.clock, seconds=5)
    canceled = {i for i, r in world.items().items() if r["status_category"] == "canceled"}
    assert canceled == {"T-5", "T-6", "T-8", "T-9"}
    assert "held" not in await shown(world)


async def test_drop_a_held_listing(world):
    h = await hold(world)
    assert await admin.held(world.repo, "desk", h["code"], "keep", who="owner", now=world.clock()) == {"closed": 0}
    assert "held" not in await shown(world)
    assert not [r for r in world.items().values() if r["status_category"] == "canceled"]


async def test_a_decision_about_other_records_than_shown_is_refused(world):
    h = await hold(world)
    world.skew += 10 * MINUTE
    await world.send(world.listing({f"T-{n}": f"T-{n} at 1/todo" for n in range(4)}))  # now six are missing
    with pytest.raises(Refused, match="changed"):
        await admin.held(world.repo, "desk", h["code"], "close", who="owner", now=world.clock())


async def test_a_listing_that_closes_reaches_the_board_once(world):
    await world.send(*[world.record(f"T-{n}") for n in range(12)])
    world.skew += 10 * MINUTE
    [r] = await world.send(world.listing({f"T-{n}": f"T-{n} at 1/todo" for n in range(10)}))
    assert r["closed"] == 2
    assert {i for i, x in world.items().items() if x["status_category"] == "canceled"} == {"T-10", "T-11"}
    assert world.events("T-10") == ["item.created", "item.updated"]


async def test_a_command_ends_when_nobody_collects_it(world):
    c = await commands.give(world.repo, "desk", {"kind": "note", "from": "human:owner", "record": "T-1", "text": "Hello"}, world.clock())
    await world.minute(ahead=25 * 60 * MINUTE)
    [row] = world.gdb.rows("select status, reason from commands where id = ?", c["id"])
    assert row == {"status": "not_sent", "reason": "too_old"}


# --- dismiss ---

async def dismiss(world, mid=None):
    [a] = [a for a in (await shown(world))["set_aside"] if mid in (None, a["id"])]
    assert await admin.dismiss(world.repo, "desk", a["id"], who="owner", now=world.clock()) == {"state": "dismissed"}


async def test_dismiss_changes_nothing_on_the_board(world):
    await world.send(world.record("T-1"))
    before, events = world.items(), world.events("T-1")
    await world.send(world.record("T-1", version=2, state="nowhere"))
    await dismiss(world)
    await world.minute()
    s = await shown(world)
    assert (s["set_aside_total"], s["set_aside"], s["waiting"]) == (0, [], 0)
    assert world.items() == before and world.events("T-1") == events
    assert [r["what"] for r in world.gdb.rows("select what from actions")] == ["dismiss"]
    with pytest.raises(Refused, match="not set aside"):
        await admin.dismiss(world.repo, "desk", "m2", who="owner", now=world.clock())
    with pytest.raises(Refused, match="not set aside"):
        await admin.try_again(world.repo, "desk", "m2", who="owner", now=world.clock())


@pytest.mark.parametrize("bad", [{"state": "nowhere"}, {"kind": "question", "question": {"text": "Which?", "status": "open"}}],
                         ids=["the_gateway_cannot_use_it", "the_board_cannot_use_it"])
async def test_the_same_bad_version_stays_off_the_page_and_a_newer_one_arrives(world, bad):
    await world.send(world.record(version=5, **bad))
    await dismiss(world)
    for v in (5, 5, 4):  # every run may send it again, under a new id
        await world.send(world.record(version=v, **bad))
        assert (await shown(world))["set_aside"] == []
    await world.send(world.record(version=6, title="still bad", **bad))
    assert [a["title"] for a in (await shown(world))["set_aside"]] == ["still bad"], "a newer bad one is told"
    await world.send(world.record(version=5, **bad))
    assert [a["title"] for a in (await shown(world))["set_aside"]] == ["still bad"], "and the old one does not hide it"
    await world.send(world.record(version=7, title="good again"))
    assert world.items()["T-1"]["title"] == "good again" and (await shown(world))["set_aside"] == []


async def test_the_same_version_put_right_arrives_after_dismiss(world):
    await world.send(world.record(version=5, state="nowhere"))
    await dismiss(world)
    await world.send(world.record(version=5, title="right now"))
    assert world.items()["T-1"]["title"] == "right now"


async def test_dismiss_a_listing_until_one_can_be_used(world):
    """A listing has no version and another id and time each run, so the same reason is the same fault."""
    def twice():
        m = world.listing({"T-1": "a"})
        m["listing"]["records"] *= 2
        return m
    await world.send(twice())
    await dismiss(world)
    await world.send(twice())
    assert (await shown(world))["set_aside"] == []
    await world.send(world.listing({}))
    await world.send(twice())
    assert len((await shown(world))["set_aside"]) == 1, "it was over in between, so it is new"


async def test_dismiss_what_has_no_record_at_all(world):
    await world.send({"contract": 1, "type": "record.changed", "record": 5})
    await dismiss(world)
    await world.send({"contract": 1, "type": "record.changed", "record": 5})
    assert (await shown(world))["set_aside"] == []


async def test_dismissed_messages_go_30_days_after_and_the_notice_stays_away(world):
    await world.send(world.record(version=5, state="nowhere"))
    world.skew += 40 * DAY  # it stood there for long
    await dismiss(world)
    world.skew += 29 * DAY
    assert await clean(world.repo, world.clock()) == 0
    world.skew += 2 * DAY
    assert await clean(world.repo, world.clock()) == 1 and world.states() == {}
    await world.send(world.record(version=5, state="nowhere"))
    assert (await shown(world))["set_aside"] == []


async def test_dismiss_while_a_newer_version_arrives(world):
    import asyncio
    await world.send(world.record(version=1, state="nowhere"))
    [a] = (await shown(world))["set_aside"]
    await asyncio.gather(admin.dismiss(world.repo, "desk", a["id"], who="owner", now=world.clock()),
                         world.send(world.record(version=2)), return_exceptions=True)
    assert world.items()["T-1"]["title"] == "T-1 at 2" and (await shown(world))["set_aside"] == []


async def test_switches(world):
    world.gdb._conn.execute("update sources set switched_on = 0 where source = 'shop'")
    assert await admin.switches(world.repo) == {"sources": {"desk": True, "shop": False}}
