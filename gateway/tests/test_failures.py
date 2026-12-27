"""Every row of the failure table in docs/gateway.md, forced. After each: nothing lost, nothing applied twice."""
import json
import sqlite3

import pytest

from loopboard_gateway import pass_on as po
from loopboard_gateway.pass_on import BoardDown
from tests.world import DAY, MINUTE, World


def settled(world, source="desk"):
    """Nothing waits, and nothing was set aside."""
    assert set(world.states(source).values()) <= {"used"}, world.states(source)


async def test_the_same_message_twice(world):
    m = world.record()
    [first] = await world.send(m)
    [second] = await world.send(m)
    assert first["status"] == "accepted" and second == {**first, "repeat": True}
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_messages_in_the_wrong_order(world):
    await world.send(world.record(version=5, title="new"))
    [late] = await world.send(world.record(version=4, title="old"))
    assert late["status"] == "older" and late["version"] == 5
    assert world.items()["T-1"]["title"] == "new"
    settled(world)


async def test_stopped_after_storing(tmp_path):
    world = World(str(tmp_path / "gateway.sqlite"))
    await world.send(world.record("T-1"), world.record("T-2"), on=False)
    assert world.items() == {} and set(world.states().values()) == {"waiting"}
    world.restart()
    await world.minute()
    assert world.items().keys() == {"T-1", "T-2"}
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_confirmation_from_the_board_lost(world):
    world.board.lose_answer = True
    await world.send(world.record(progress=[{"id": "p1", "at": world.iso(), "by": "x", "kind": "comment", "text": "Half way."}]))
    assert world.items()["T-1"]["title"] == "T-1 at 1", "the board has it"
    assert world.events("T-1") == ["item.created"]
    world.board.lose_answer = False
    world.skew += po.RETRY[0] * 1000
    await world.minute()
    assert world.events("T-1") == ["item.created"], "used once"
    assert len(world.bdb.rows("select * from progress")) == 1
    settled(world)


async def test_board_down_for_a_while(world):
    world.board.down = True
    for v in range(1, 4):
        [r] = await world.send(world.record(version=v))
        assert r["status"] == "accepted", "the gateway still accepts"
    for _ in range(200):
        said = await world.minute()
        assert isinstance(said["desk"], BoardDown)
    assert {m["tries"] for m in world.gdb.rows("select tries from messages")} == {0}, "waiting uses up no tries"
    world.board.down = False
    await world.minute()
    assert world.items()["T-1"]["title"] == "T-1 at 3"
    settled(world)


async def test_one_record_the_board_cannot_use(world):
    got = await world.send(world.record("T-1"), world.record("T-2", kind="context", project="NOPE", context={"summary": "x"}), world.record("T-3"))
    assert [r["status"] for r in got] == ["accepted"] * 3
    assert world.items().keys() == {"T-1", "T-3"}, "the others go through"
    [aside] = world.gdb.rows("select reason, aside_by, tries from messages where state = 'aside'")
    assert "NOPE" in aside["reason"] and aside["aside_by"] == "board" and aside["tries"] == 1, "no use in trying again"


async def test_a_record_the_gateway_cannot_use(world):
    got = await world.send(world.record("T-1"), world.record("T-2", state="somewhere"), world.record("T-3"))
    assert [r["status"] for r in got] == ["accepted", "set_aside", "accepted"]
    assert "state" in got[1]["reason"]
    assert world.items().keys() == {"T-1", "T-3"}


async def test_a_temporary_error_on_one_record(world):
    world.board.fail_on = "T-2"
    await world.send(world.record("T-1"), world.record("T-2"), world.record("T-3"))
    assert world.items().keys() == {"T-1", "T-3"}
    waits = []
    for seconds in po.RETRY:
        [m] = world.gdb.rows("select state, due, tries from messages where state != 'used'")
        assert m["state"] == "waiting"
        waits.append(round((m["due"] - world.clock()) / 1000))
        await world.minute(ahead=seconds * 1000 + po.GRACE)
    assert waits == [60, 300, 900, 3600, 21600]
    [m] = world.gdb.rows("select state, reason from messages where state != 'used'")
    assert m["state"] == "aside" and "tried 6 times: a passing trouble" == m["reason"]


async def test_a_temporary_error_that_passes(world):
    world.board.fail_on = "T-1"
    await world.send(world.record())
    world.board.fail_on = None
    await world.minute(ahead=2 * MINUTE)
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_a_record_that_breaks_the_board_does_not_stop_the_others(world):
    world.board.break_on = "T-2"
    await world.send(world.record("T-1"), world.record("T-2"), world.record("T-3"))
    assert world.items().keys() == {"T-1", "T-3"}
    [m] = world.gdb.rows("select tries, reason from messages where state = 'waiting'")
    assert m["tries"] == 1 and "CPU time" in m["reason"]


@pytest.mark.parametrize("when", ["insert into messages", "insert into records", "update sources"])
async def test_the_gateways_own_database_refuses_a_write(world, when):
    def refuse(sql):
        if sql.startswith(when):
            raise sqlite3.OperationalError("database or disk is full")
    world.gdb.refuse = refuse
    m = world.record()
    status, got, waits = await world.ask("POST", "/messages", {"messages": [m]})
    assert (status, got["error"], waits) == (503, "not_stored", None), "it says so, and does not say accepted"
    assert world.gdb.rows("select * from messages") == [] and world.items() == {}
    world.gdb.refuse = None
    [r] = await world.send(m)  # the connector sends it again on its next run
    assert r["status"] == "accepted" and "repeat" not in r
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_the_database_refuses_the_mark_that_a_message_was_used(world):
    def refuse(sql):
        if "set state = 'used'" in sql:
            raise sqlite3.OperationalError("database is locked")
    world.gdb.refuse = refuse
    with pytest.raises(sqlite3.OperationalError):
        await world.send(world.record())
    assert world.states() == {"m1": "waiting"} and world.events("T-1") == ["item.created"]
    world.gdb.refuse = None
    await world.minute()
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_an_answer_that_never_reached_the_connector(world):
    m = world.record()
    await world.ask("POST", "/messages", {"messages": [m]})  # stored; the connector heard nothing and sends it again
    [r] = await world.send(m)
    assert r["repeat"] is True and r["status"] == "accepted"
    await world.minute()
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_a_newer_message_overtakes_one_that_is_retried(world):
    world.board.fail_on = "T-1"
    await world.send(world.record(version=1, title="old"))
    world.board.fail_on = None
    await world.send(world.record(version=2, title="new"))
    await world.minute(ahead=2 * MINUTE)
    assert world.items()["T-1"]["title"] == "new", "the retried one came later and changed nothing"
    settled(world)


async def test_gone_overtakes_the_change_before_it(world):
    world.board.fail_on = "T-1"
    await world.send(world.record(version=1))
    world.board.fail_on = None
    await world.send(world.gone(version=2))
    await world.minute(ahead=2 * MINUTE)
    assert world.items() == {}, "a record that is gone does not come back by an older message"
    settled(world)


async def test_two_requests_at_the_same_moment(world):
    import asyncio
    ms = [world.record(f"T-{n}") for n in range(12)]
    got = await asyncio.gather(*(world.send(m) for m in ms))
    assert all(r[0]["status"] == "accepted" for r in got)
    assert len(world.items()) == 12
    assert len({m["seq"] for m in world.gdb.rows("select seq from messages")}) == 12, "each has its own place in the line"
    settled(world)


async def test_passed_on_twice_at_the_same_moment(world):
    import asyncio
    await world.send(world.record(), on=False)
    world.skew += MINUTE
    await asyncio.gather(*(po.pass_on(world.repo, world.board, "desk", clock=world.clock, seconds=5) for _ in range(4)))
    assert world.events("T-1") == ["item.created"]
    settled(world)


async def test_a_slow_source_does_not_delay_another(world):
    world.board.slow = {"desk": 3}
    await world.send(*[world.record(f"D-{n}") for n in range(100)], on=False)
    await world.send(world.record("S-1"), key="kit-other-key", on=False)
    import asyncio
    run = asyncio.create_task(world.minute())
    await asyncio.sleep(0.5)
    assert world.items("shop").keys() == {"S-1"} and world.items("desk") == {}
    await run


async def test_a_failing_source_does_not_delay_another(world):
    world.board.break_on = "D-0"
    await world.send(*[world.record(f"D-{n}") for n in range(20)], on=False)
    await world.send(world.record("S-1"), key="kit-other-key", on=False)
    await world.minute()
    assert world.items("shop").keys() == {"S-1"} and len(world.items("desk")) == 19


async def test_very_large_messages_go_in_smaller_calls(world):
    big = [world.record(f"B-{n}", later="x" * 900_000) for n in range(5)]
    for m in big:
        await world.send(m, on=False)
    await po.pass_on(world.repo, world.board, "desk", clock=world.clock, seconds=10)
    assert [len(ids) for _, ids in world.board.calls] == [2, 2, 1] and len(world.items()) == 5
    settled(world)


async def test_used_messages_go_after_30_days_and_set_aside_ones_stay(world):
    await world.send(world.record("T-1"), world.record("T-2", state="nowhere"))
    world.skew += 29 * DAY
    await po.clean(world.repo, world.clock())
    assert len(world.states()) == 2
    world.skew += 2 * DAY
    assert await po.clean(world.repo, world.clock()) == 1
    assert list(world.states().values()) == ["aside"]
    world.skew += 400 * DAY
    await po.clean(world.repo, world.clock())
    assert list(world.states().values()) == ["aside"], "it stays until it is solved"
    await world.send(world.record("T-2", version=2))
    assert set(world.states().values()) == {"used"}, "a newer version solves it"
    world.skew += 31 * DAY
    await po.clean(world.repo, world.clock())
    assert world.states() == {}
    [r] = await world.send(world.record("T-1", version=1))
    assert r["status"] == "accepted", "what the gateway knows of a record outlives its messages"


async def test_the_minute_check_cleans_at_night(world):
    await world.send(world.record())
    world.skew += 31 * DAY
    world.skew += (18 * 60 * MINUTE - world.clock()) % DAY
    await world.minute(ahead=0)
    assert world.states() == {}


async def test_the_board_hears_what_the_source_declared(world):
    await world.send(world.record())
    [r] = world.bdb.rows("select commands from source_commands where source = 'desk'")
    assert json.loads(r["commands"]) == sorted(json.loads(world.gdb.rows("select commands from sources where source = 'desk'")[0]["commands"]))
