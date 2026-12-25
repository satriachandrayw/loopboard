"""What the 24-hour trial calls good, worth a look, or a reason to go back."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from trial import BOARD_SQL, GATEWAY_SQL, verdict  # noqa: E402

NOW = 1_800_000_000
GATE = {"waiting": 0, "waiting_minutes": 0, "aside": 0, "tries": 0, "messages": 60}
BOARD = {"title": "Gateway trial 1, run 20", "made_twice": 0, "others_quiet": None}


def sent(n=20, failed=()):
    return [{"n": i, "at": NOW - (n - i + 1) * 900, "ok": i not in failed} for i in range(1, n + 1)]


@pytest.mark.parametrize(("runs", "gate", "board", "rows", "word"), [
    (sent(), {}, {}, 1500, "GOOD"),
    (sent(), {"waiting": 2, "waiting_minutes": 4}, {}, 1500, "GOOD"),
    (sent(), {}, {"title": "Gateway trial 1, run 19"}, 1500, "GO BACK"),
    (sent(), {}, {"title": None}, 1500, "GO BACK"),
    (sent(), {}, {"made_twice": 1}, 1500, "GO BACK"),
    (sent(), {"waiting": 5, "waiting_minutes": 11}, {}, 1500, "GO BACK"),
    (sent(failed=(18, 19, 20)), {}, {"title": "Gateway trial 1, run 17"}, 1500, "GO BACK"),
    (sent(failed=(3, 9)), {}, {}, 1500, "GO BACK"),
    (sent(failed=(3,)), {}, {}, 1500, "LOOK"),
    (sent(), {"aside": 1}, {}, 1500, "LOOK"),
    (sent(), {"tries": 1}, {}, 1500, "LOOK"),
    (sent(), {}, {}, 20_000, "LOOK"),
    (sent(), {}, {"others_quiet": "shop"}, 1500, "LOOK"),
    ([], {}, {"title": None}, 0, "LOOK")])
def test_verdict(runs, gate, board, rows, word):
    got, why = verdict(runs, GATE | gate, BOARD | board, rows, NOW)
    assert got == word and bool(why) == (word != "GOOD"), why


def test_a_run_of_a_moment_ago_may_still_be_on_its_way():
    runs = [*sent(), {"n": 21, "at": NOW - 60, "ok": True}]
    assert verdict(runs, GATE, BOARD, None, NOW)[0] == "GOOD"


async def test_the_reads_fit_both_databases(world):
    await world.send(world.record())
    assert world.gdb.rows(GATEWAY_SQL)[0].keys() == GATE.keys() and world.bdb.rows(BOARD_SQL)[0].keys() == BOARD.keys()
