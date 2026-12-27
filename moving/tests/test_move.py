"""The switch and the way back: nothing lost, doubled or closed by mistake, and nothing older arrives after going back."""
import asyncio
import fcntl
import time
from pathlib import Path

import move
import pytest
from loopboard import source_runs
from loopboard.db import Repo as BoardRepo

from .conftest import NAMES, write

KEYS = set(NAMES.values())


def state(here) -> tuple[str, str]:
    """What the Sources page says: how the source is, and by which way it reports."""
    [s] = asyncio.run(source_runs.listing(BoardRepo(here.live.db), now=int(time.time())))
    return s["state"], s["route"]


def test_there_and_back_and_there_again(here, wiki):
    assert here.old() is None
    [first] = here.live.db.rows("select first_heard_at from source_runs")
    was = here.records
    assert here.move("switch") and here.said[-1].startswith("SWITCHED. The connector is in charge. 5 records")
    assert here.records == was and here.via == {k: k for k in KEYS} and state(here) == ("good", "gateway")

    write(wiki, "Acme", "second")
    assert here.run() is None
    assert "second" in here.records["ACME"]["summary"]

    was = here.records
    assert here.move("back") and "all the same as before" in here.said[-1]
    assert here.records == was and here.via == {k: None for k in KEYS} and state(here) == ("good", "direct")

    # The old script brings a change the gateway never saw; then the switch again.
    write(wiki, "Desk", "third")
    assert here.run() is None
    assert here.move("switch")
    assert "third" in here.records["DESK"]["summary"] and here.via == {k: k for k in KEYS}
    (wiki / "projects" / "Card.md").unlink()  # and a page that goes now goes from the board, as the gateway knows it
    here.gate.db.rows("update records set at = at - 900000")
    assert here.run() is None
    assert here.records.keys() == KEYS - {"CARD"}
    assert here.live.db.rows("select source, first_heard_at from source_runs") == [{"source": "wiki", **first}]


def test_nothing_that_was_on_its_way_arrives_after_going_back(here, wiki):
    assert here.move("switch")
    here.connected = False  # the board takes nothing from the gateway for a while
    write(wiki, "Acme", "older")
    here.run()
    assert here.gateway("select count(*) as n from messages where state = 'waiting'")[0]["n"] > 0
    write(wiki, "Acme", "newer")
    assert here.move("back")
    assert "They were dropped" in here.said[-2] and "newer" in here.records["ACME"]["summary"]
    here.connected = True
    here.settle()
    assert "newer" in here.records["ACME"]["summary"] and here.via["ACME"] is None
    assert "refused the run (403)" in here.new()  # and nobody can send anything by hand
    assert "newer" in here.records["ACME"]["summary"]


def test_a_message_set_aside_cannot_be_tried_again_after_going_back(here):
    assert here.move("switch")
    here.gate.db.rows("update messages set state = 'aside', aside_at = 1, aside_by = 'board', reason = 'no' where subject = 'r:ACME'")
    assert here.move("back")
    assert here.gateway("select count(*) as n from messages where state in ('waiting', 'aside')") == [{"n": 0}]


def test_a_note_that_cannot_be_read_stops_the_switch(here, wiki):
    assert here.old() is None
    was = here.records

    def broken(h):  # between the old script's last run and the connector's first
        if Path(h.s["flag"]).exists():
            (wiki / "projects" / "Acme.md").write_bytes(b"\xff")
        else:
            write(wiki, "Acme")
    here.on_run = broken
    assert not here.move("switch")
    assert here.said[0].startswith("NOT SWITCHED: the run of the connector was not good: partly_good") and "Returning to the old script." in here.said[0]
    assert here.said[-1].startswith("BACK.") and here.records == was and not Path(here.s["flag"]).exists()


def test_a_change_between_the_two_runs_is_no_silent_difference(here, wiki):
    here.on_run = lambda h: write(wiki, "Acme", "other" if Path(h.s["flag"]).exists() else "first")
    assert not here.move("switch")
    assert "ACME: summary" in here.said[0] and not Path(here.s["flag"]).exists()


def test_an_old_script_that_fails_changes_nothing(here, wiki):
    wiki.rename(wiki.with_name("away"))
    with pytest.raises(move.Stop, match="the old script failed.*Nothing was changed"):
        here.move("switch")
    assert not Path(here.s["flag"]).exists()


def test_a_wiki_that_is_away_closes_nothing(here, wiki):
    assert here.move("switch")
    was = here.records
    here.gate.db.rows("update records set at = at - 900000")
    wiki.rename(wiki.with_name("away"))
    assert '"outcome": "failed"' in here.run()
    assert here.records == was
    wiki.with_name("away").rename(wiki)
    (wiki / "projects" / "Acme.md").write_bytes(b"\xff")
    write(wiki, "Desk", "new")
    assert here.run() is None
    assert here.records["ACME"] == was["ACME"] and "new" in here.records["DESK"]["summary"]
    assert "Acme.md is not readable text" in str(here.live.shown()["run"]["skipped"])


def test_a_project_without_a_page_keeps_its_empty_line(here, wiki):
    (wiki / "projects" / "East.md").unlink()
    assert here.move("switch")
    assert "1 projects have no page in the wiki" in here.said[-1] and here.via["EAST"] is None
    assert here.move("back")


def test_stopped_halfway_it_can_be_started_again(here, wiki):
    assert here.move("switch")
    was = here.records
    here.gateway("update sources set switched_on = 0")  # `back` was killed right after its first step
    assert "403" in here.run()
    assert here.move("back") and here.records == was
    assert here.move("back") and "already" in here.said[-2]


def test_it_waits_for_a_run_that_is_going(here):
    lock = Path(here.s["lock"])
    lock.parent.mkdir()
    with lock.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(move.Stop, match="15 minutes. Nothing was changed"):
            here.move("switch")
    assert here.slept == move.RUN_TIMEOUT


def test_no_answer_during_the_switch_goes_back(here, monkeypatch):
    """The network goes right after the flag was turned, and comes back."""
    real, n = here.board, []

    def board(sql):
        if Path(here.s["flag"]).exists() and not n:
            n.append(1)
            raise move.Stop("board_sql did not answer")
        return real(sql)
    here.board = board
    assert not here.move("switch")
    assert "it could not be checked: board_sql did not answer" in here.said[0] and here.said[-1].startswith("BACK.")
    assert not Path(here.s["flag"]).exists() and here.via == {k: None for k in KEYS}


def test_no_switch_before_the_days_of_comparison_were_good(here, tmp_path):
    here.s["state"] = str(tmp_path)
    for said in ("", "ok   1\nok   2\n", "ok   1\nlook 2\nok   3\n"):
        (tmp_path / "days.txt").write_text(said)
        with pytest.raises(move.Stop, match="Nothing was changed"):
            here.move("switch")
    (tmp_path / "days.txt").write_text("ok   1\nok   2\nok   3\n")
    assert here.move("switch")


def test_a_database_that_does_not_answer_is_asked_again(tmp_path):
    (tmp_path / "db.sh").write_text('echo x >> "$1"; [ "$(wc -l < "$1")" -ge 3 ] && echo \'say [{"results": [{"n": 1}]}]\' || { echo \'{"text": "gone away"}\'; exit 1; }')
    w = move.World({"board_sql": ["bash", str(tmp_path / "db.sh"), str(tmp_path / "n"), "{sql}"], "gateway_sql": ["bash", "-c", "echo '{\"text\": \"no such column: c.record at offset 9\"}'; exit 1"]})
    w.sleep = lambda s: None
    assert w.board("select 1") == [{"n": 1}]
    with pytest.raises(move.Stop, match="older than this program: no such column: c.record$"):
        w.gateway("select 1")


def test_a_connector_that_cannot_start_and_a_job_that_ignores_the_flag(here, monkeypatch):
    def crash(h):
        if Path(h.s["flag"]).exists():
            raise PermissionError(13, "Permission denied")
    here.on_run = crash
    assert not here.move("switch")
    assert "Permission denied" in here.said[0] and not Path(here.s["flag"]).exists() and here.gateway("select switched_on as n from sources") == [{"n": 0}]
    here.on_run = None
    monkeypatch.setattr(here, "new", here.old)  # the job was not changed yet: it runs the old script whatever the flag says
    assert not here.move("switch")
    assert "no report of the connector" in here.said[2] and here.said[-1].startswith("BACK.") and here.records.keys() == KEYS
    assert move.World({"run": ["/nowhere"]}).run() == "it could not be started: No such file or directory"


def test_a_page_that_went_while_the_board_was_away_is_gone_after_going_back(here, wiki):
    assert here.move("switch")
    here.gate.db.rows("update records set at = at - 900000")
    here.connected = False
    (wiki / "projects" / "Card.md").unlink()
    assert here.run() is None
    assert here.gateway("select count(*) as n from messages where state = 'waiting' and type = 'listing'") == [{"n": 1}]
    assert here.records["CARD"]["summary"]
    assert here.move("back")
    assert not any(here.records["CARD"].values()) and here.records.keys() == KEYS


def test_no_way_back_while_an_answer_is_on_its_way(here):
    """The wiki takes none, but a later source does: closed too early, nobody would hear whether it arrived."""
    assert here.move("switch")
    here.gate.db.rows("insert into commands(source, id, kind, body, status, seq, at, expires, changed_at) "
                      "values ('wiki', 'c1', 'note', '{\"id\": \"c1\", \"kind\": \"note\", \"at\": \"2026-12-27T00:00:00Z\"}', 'waiting', 1, 1, 9999999999999, 1)")
    with pytest.raises(move.Stop, match="1 answers or notes of yours are still on their way.*Nothing was changed"):
        here.move("back")
    assert Path(here.s["flag"]).exists() and here.gateway("select switched_on as n from sources") == [{"n": 1}]
    here.gate.db.rows("update commands set status = 'delivered', rev = 1")  # reported, and the board hears it with the next passing on
    assert here.move("back")
    assert here.gateway("select told as n from commands") == [{"n": 1}]
