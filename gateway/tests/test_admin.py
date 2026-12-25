"""What a person or an agent decides on the Sources page."""
import json

import pytest

from loopboard_gateway import admin, commands
from loopboard_gateway.pass_on import pass_on
from loopboard_gateway.source import Refused
from tests.world import MINUTE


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
