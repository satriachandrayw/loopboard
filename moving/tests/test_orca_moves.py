"""Orca's comparison, its switch and its way back: several bots that are one source, changes all day, and messages on their way."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import boards
import compare
import pytest
from contract_kit.standin import Server
from loopboard.auth import new_token
from loopboard.db import Repo as BoardRepo
from loopboard_gateway import commands as gate_commands
from loopboard_gateway.db import Repo as GateRepo
from move import Move, Stop

from .conftest import ROOT
from .test_compare import LIVE, last

KIT, CONNECTOR = ROOT / "sources" / "orca" / "kit", ROOT / "sources" / "orca" / "connector"
sys.path.insert(0, str(KIT))
import made_up  # noqa: E402

PROJECTS = [{"id": 1, "key": "DEMO", "name": "Demo", "created_at": 1}, {"id": 2, "key": "SITE", "name": "Site", "created_at": 1}]
ALL = json.loads((CONNECTOR / "connector.json").read_text())


class Here:
    """The live board, its gateway, a made-up Orca, and the job that runs either the old script for each bot or the connector."""

    def __init__(self, tmp: Path):
        self.tmp, self.said, self.slept, self.on_run, self.connected = tmp, [], 0, None, True
        self.live = boards.Board(tmp / "board.db", "orca", PROJECTS)
        self.gate = boards.Gateway(tmp / "gateway.db", self.live, ALL)
        self.gate.db.rows("update sources set can_look_up = 1")
        self.w = made_up.fill(tmp / "orca")
        self.config, self.old_configs = made_up.settings(self.w, tmp / "config", url=self.live.server.url, token_env="OLD_KEY")
        self.s = {"source": "orca", "flag": str(tmp / "moved" / "orca"), "lock": str(tmp / "locks" / "orca"), "queue": "orca", "busy": True}
        sql = ("insert into items(source, external_id, title, url, status_category, last_activity_at, created_at, updated_at, project_id, filing) values "
               "('github', 'acme/app#7', 'Pages', 'https://github.com/acme/app/pull/7', 'review', 1, 1, 1, 1, 'unfiled'), "
               "('github-issues', 'acme/app#3', 'Pages are slow', 'https://github.com/acme/app/issues/3', 'todo', 1, 1, 1, 1, 'unfiled')")
        self.live.db.rows(sql)
        self.live.db.rows("insert into epics(project_id, seq, key, title, goal, manual_column, board_column, stage, last_activity_at, created_at, updated_at) values (2, 1, 'SITE-E1', 'Banner', '', 'todo', 'todo', 'build', 1, 1, 1)")
        self.ask("D-12", "Blue or red?", ["Blue", "Red"], {"kind": "orca_chat", "ref": "c-main"})
        self.ask("D-13", "Push it?", ["Yes", "Hold"], {"kind": "orca_chat", "ref": "c-8"}, at=int(time.time()) - 5 * 3600)

    def ask(self, code, question, options, place, at=None):
        """A question of today's asks script, which has not moved."""
        key, hashed = new_token()
        self.live.db.rows("insert or ignore into api_tokens(name, token_hash, scopes, source, created_at) values ('asks', ?, 'ingest', 'hermes-asks', 0)", hashed)
        it = {"external_id": code, "title": question, "status_category": "todo", "waiting_on": "human:owner", "question": question, "answer_how": "Reply", "reply_code": code,
              "last_activity_at": "2026-12-01T00:00:00Z", "project_key": "DEMO", "decision": {"status": "open", "options": options, "asked_in": place, "created_at": at or int(time.time()) - 60}}
        from loopboard.ingest import ingest_items
        from loopboard.model import ItemIn
        self.live._alone(ingest_items(BoardRepo(self.live.db), source="hermes-asks", items=[ItemIn(**it)], actor="t", via="t", now=int(time.time())))

    # what move.py asks of the world
    def board(self, sql):
        return self.live.db.rows(sql)

    def settle(self):
        if self.connected:
            self.gate.settle()

    def gateway(self, sql):
        self.settle()
        return self.gate.db.rows(sql)

    def sleep(self, seconds):
        self.slept += seconds
        time.sleep(seconds if seconds <= 1 else 0)

    def run(self):
        if self.on_run:
            self.on_run(self)
        return (self.new if Path(self.s["flag"]).exists() else self.old)()

    def warm(self):
        return self._start([sys.executable, "-I", str(CONNECTOR), "--config", str(self.config), "--warm"], {})

    def _start(self, argv, env):
        r = subprocess.run(argv, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(self.tmp), **env})
        return None if r.returncode == 0 else " ".join((r.stdout + r.stderr).split())[-400:]

    def old(self):
        wrong = [self._start([sys.executable, "-m", "loopboard_connectors.cli", "sync", "orca", "--config", str(f)],
                             {"PYTHONPATH": str(ROOT / "connectors" / "src"), "OLD_KEY": self.live.key, "LOOPBOARD_EVERY_MINUTES": "5"})
                 for f in sorted((self.tmp / "config").glob("connectors-orca-*.toml"))]
        return next((x for x in wrong if x), None)

    def new(self):
        wrong = self._start([sys.executable, "-I", str(CONNECTOR), "--config", str(self.config)], {"LOOPBOARD_ADDRESS": self.gate.server.url, "LOOPBOARD_KEY": self.gate.key})
        self.settle()
        return wrong

    def move(self, way):
        with Move(self.s, self, say=self.said.append) as m:
            return getattr(m, way)()

    def give(self, kind="note", record="1", text="Please add a test."):
        """He presses Nudge on the page of the item's task."""
        [task] = self.live.db.rows("select t.key from tasks t join items i on i.task_id = t.id where i.source = 'orca' and i.record = ?", record)
        c = {"id": f"c{time.time_ns()}", "kind": kind, "from": "human:owner", "record": record, "text": text, "task": {"key": task["key"], "summary": "x"}}
        return self.live._alone(gate_commands.give(GateRepo(self.gate.db), "orca", c, boards.clock()))["id"]

    def state(self, cid):
        return self.gate.db.rows("select status from commands where id = ?", cid)[0]["status"]

    @property
    def records(self):
        return self.live.shown()["records"]

    def history(self):
        """Every row of history, without what only says when a sync saw it."""
        # The one item without a project: its comments arrive only with the connector (cases/orca.py, cause).
        return {"lines": self.live.db.rows("select * from progress where item_id not in (select id from items where external_id = 'third#5') order by id"), "events": self.live.db.rows("select * from events order by id"),
                "tasks": self.live.db.rows("select id, key, status, waiting_on, summary, origin_item_id, last_activity_at from tasks order by id"),
                "questions": self.live.db.rows("select reply_code, status, answer, task_id from decisions order by id"),
                "filing": self.live.db.rows("select id, external_id, filing, task_id, epic_id, project_id from items order by id")}

    def close(self):
        for x in (self.live, self.gate):
            x.server.close()


@pytest.fixture
def here(tmp_path):
    h = Here(tmp_path)
    assert h.old() is None and h.old() is None  # a worker joins its item's task on the next run
    yield h
    h.close()


# --- old and new on the same input ---

@pytest.fixture
def s(here, tmp_path):
    (tmp_path / "live.py").write_text(LIVE)
    return {"source": "orca", "label": "Orca", "days": 3, "every_minutes": 480, "state": str(tmp_path / "state"), "connector": str(CONNECTOR),
            "live": [sys.executable, str(tmp_path / "live.py"), str(tmp_path / "board.db"), "{name}", "{sql}", "{out}"],
            "orca": {"config": str(here.config), "old_configs": here.old_configs, "old_code": str(ROOT / "connectors" / "src")}}


def test_both_ways_give_the_same_board_through_a_day_of_changes(here, s):
    w = here.w

    def day(n, change=None):
        if change:
            change()
            here.old()
        assert compare.tick(s, 1_000_000 + n * 480 * 60) is None or n >= 3
        e = last(s)
        assert "no_comparison" not in e, e
        assert compare.unexplained(e, []) == [], compare.words(s)
        return e
    first = day(0)
    assert first["records"] >= 20
    day(1, lambda: (w.item(1, "Second", title="Move all pages"), w.event(1, text="Half of it is done."), w.event(2, actor="owner", text="Blue or red? (D-12) → Blue", answers="e3"),
                    w.item(2, status="in_progress", question=None), made_up.worker(w, "ctx_a1", activity="idle")))
    day(2, lambda: (w.faults(bots=["Third"]), w.item(22, "Third"), w.item(4, title="Write the big banner", closedAt=made_up.now()), [w.event(1, text=f"Step {n}.") for n in range(14)]))
    after = day(3, lambda: (w.faults(), w.item(50, "Third", links=[made_up.pull(50)]), w.item(6, status="canceled", closedAt=made_up.now())))
    assert {"second#1", "third#50"} <= set(after["changed"]) | {r for e in compare._log(Path(s["state"])) for r in e["changed"]} and after["records"] == first["records"] + 1


def test_a_first_comparison_that_was_stopped_halfway_begins_again(here, s, monkeypatch):
    """Else both private boards go on with only a part of what the live one has."""
    real = boards.D1.rows

    def stops(self, sql, *args):
        if sql.startswith("insert into items("):
            raise KeyboardInterrupt
        return real(self, sql, *args)
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(boards.D1, "rows", stops)
        compare.tick(s, 1)
    state = Path(s["state"])
    assert (state / "old-board.db").exists() and not boards.started(state / "old-board.db")
    compare.tick(s, 2)
    assert all(boards.started(state / f"{x}-board.db") for x in ("old", "new")) and compare.unexplained(last(s), []) == [], compare.words(s)


def test_the_comments_of_an_item_filed_by_hand_are_no_difference_in_the_first_comparison(here, s):
    """It has no project of its own, so the old script reads them only after the board said that it has a task."""
    here.w.item(60, "Helper", status="done", closedAt=made_up.now())
    here.w.event(60, text="All done.")
    here.old()
    here.live.db.rows("update items set filing = 'standalone', project_id = 1, task_id = (select min(id) from tasks) where external_id = 'helper#60'")
    compare.tick(s, 1)
    assert compare.unexplained(last(s), []) == [], compare.words(s)


def test_every_planted_difference_is_found(s):
    compare.tick(s, 1)
    got = compare.prove(s)
    assert got and all(ok for ok, _ in got), [x for x in got if not x[0]]
    assert {what for _, what in got} >= {"a line of history that is missing (text)", "no sign of life for an hour (status)", "another task (task)"}


@pytest.mark.parametrize("wrong, sort", [(('"in_progress": ("in_progress", "worker")', '"in_progress": ("todo", "worker")'), "status"),
                                         (('"type": "delivered_by"', '"type": "closes"'), "task")])
def test_a_connector_that_is_wrong_is_found(s, tmp_path, wrong, sort):
    import shutil
    shutil.copytree(CONNECTOR, tmp_path / "wrong")
    f = tmp_path / "wrong" / "items.py"
    assert wrong[0] in f.read_text()
    f.write_text(f.read_text().replace(*wrong))
    s["connector"] = str(tmp_path / "wrong")
    compare.tick(s, 1)
    assert sort in {d["sort"] for d in last(s)["differences"] if d["cause"] is None} or sort == "task" and last(s)["differences"]


# --- there and back ---

def test_the_switch_changes_nothing_people_see_and_neither_does_the_way_back(here):
    was, history = here.records, here.history()
    assert here.move("switch"), here.said
    assert here.said[-1].startswith("SWITCHED.") and here.records.keys() == was.keys()
    assert here.history() == history, "no line of history, no task and no question moved"
    vias = here.live.db.rows("select external_id, record, record_kind from items where source = 'orca'")
    assert {r["external_id"]: r["record"] for r in vias}["helper#1"] == "1" and sum(r["record_kind"] is None for r in vias) <= 2
    assert here.move("back"), here.said
    assert here.history() == history
    assert not here.live.db.rows("select 1 from items where record_kind is not null")
    assert here.move("switch") and here.history() == history
    assert here.move("back") and here.history() == history


def test_what_changes_at_the_source_during_the_switch_does_not_stop_it(here):
    def busy(h):
        if Path(h.s["flag"]).exists():
            h.w.item(20, title="Changed between the two runs")
            h.w.item(40, "Second", title="New between the two runs", links=[made_up.pull(40)])
            h.w.event(3, text="Still waiting.")
    here.on_run = busy
    assert here.move("switch"), here.said
    assert "changed at the source meanwhile" in here.said[-1]
    here.move("back")
    here.s["busy"] = False
    here.w.item(20, title="First")
    here.old()

    def again(h):
        if Path(h.s["flag"]).exists():
            h.w.item(20, title="Changed again")
    here.on_run = again
    assert not here.move("switch") and any("NOT SWITCHED: third#20: title" in x for x in here.said)


@pytest.mark.parametrize("stuck", [False, True])
def test_the_switch_waits_as_long_as_records_keep_arriving(here, stuck):
    """A thousand records take the board many minutes. One that stops taking them does not hold the switch up for ever."""
    real, left = here.gateway, [200]

    def slow(sql):
        rows = real(sql)
        if Path(here.s["flag"]).exists() and "as waiting" in sql and left[0]:
            left[0] -= 0 if stuck and left[0] <= 100 else 1
            rows[0]["waiting"] = left[0]
        return rows
    here.gateway = slow
    assert here.move("switch") is not stuck, here.said
    assert not stuck or any("nothing more arrived (100 messages still wait)" in x for x in here.said)


@pytest.mark.parametrize("more, known", [({}, True), ({"status": "in_progress"}, False), ({"lines": 1}, False), ({"newest_line": "50 Helper: older"}, False)])
def test_old_comments_of_closed_work_may_come_in_at_the_switch_but_none_may_go(here, more, known):
    """The live board never got the comments from before the old script read any. On a private board both sides read them all."""
    from shown import Difference
    was = {"status": "done", "filing": "standalone", "project": "DEMO", "lines": 2, "newest_line": "100 Helper: a"}
    now = was | {"lines": 7} | more
    d = Difference("helper#1", "text", "lines", 2, now["lines"])
    assert here_knows(here, d, was, now) is known


def here_knows(here, d, was, now) -> bool:
    with Move(here.s, here, say=here.said.append) as m:
        return m._known(d, {"records": {d.record: was}}, {"records": {d.record: now}})


def test_a_message_in_the_old_queue_stops_the_switch(here):
    here.live.db.rows("insert into runner_messages(runner, kind, target, created_by, created_at) values ('orca', 'comment', 'orca:helper#1', 'human:owner', 1)")
    with pytest.raises(Stop, match="1 messages of yours still wait in the old queue"):
        here.move("switch")
    assert not Path(here.s["flag"]).exists()
    here.live.db.rows("update runner_messages set delivered_at = 2")
    assert here.move("switch")


def test_one_that_slips_into_the_old_queue_is_told(here):
    def press(h):
        if Path(h.s["flag"]).exists() and not h.live.db.rows("select 1 from runner_messages"):
            h.live.db.rows("insert into runner_messages(runner, kind, target, created_by, created_at) values ('orca', 'comment', 'orca:helper#1', 'human:owner', 1)")
    here.on_run = press
    assert here.move("switch") and "came into the old queue" in here.said[-1]
    assert here.live.db.rows("select target from runner_messages") == [{"target": "orca:helper#1"}], "as the one who brings it knows it"


def test_no_way_back_while_a_message_is_on_its_way_and_it_arrives_once(here):
    assert here.move("switch")
    c = here.give()
    with pytest.raises(Stop, match="still on their way"):
        here.move("back")
    here.w.faults(say="lost")  # Orca has it, and nobody heard
    assert here.run() is None
    assert here.w.times(c) == 1 and here.state(c) == "delivered"
    here.w.faults()
    here.run()
    assert here.move("back"), here.said
    assert any("have no reply yet" in x for x in here.said) and here.w.times(c) == 1
    for _ in range(2):
        here.old()
    assert here.w.times(c) == 1


def test_a_message_nobody_can_tell_about_does_not_block_the_way_back_for_ever(here):
    assert here.move("switch")
    c = here.give()
    here.gate.db.rows("update commands set status = 'unsure' where id = ?", c)
    with pytest.raises(Stop, match="still on their way"):
        here.move("back")
    here.gate.db.rows("update commands set expires = 1, told = rev where id = ?", c)
    assert here.move("back") and any("nobody can say whether they arrived" in x for x in here.said)


def test_a_bot_that_cannot_be_read_closes_nothing_after_the_switch(here):
    assert here.move("switch")
    here.gate.db.rows("update records set at = at - 900000")
    was = here.records
    here.w.faults(bots=["Third"])
    assert here.run() is None
    now = here.records
    assert {n: r["status"] for n, r in now.items()} == {n: r["status"] for n, r in was.items()}
    assert here.live.shown()["run"]["outcome"] == "partly_good"
    here.w.faults()
    here.w.change(lambda x: x["items"].pop("20"))  # and one that is really gone is closed
    here.gate.db.rows("update records set at = at - 900000")
    here.run()
    assert {n for n in was if here.records[n]["status"] != was[n]["status"]} == {"second#20" if 20 % 3 == 1 else "third#20"}


def test_what_was_stuck_when_we_went_back_comes_again_from_the_old_script(here):
    """`back` drops what did not reach the board. The old script sends all of it: every line since its own last run, and a close."""
    assert here.move("switch")
    here.connected = False
    for n in range(14):
        here.w.event(3, text=f"Stuck {n}.")
    here.w.item(21, status="done", closedAt=made_up.now())
    here.run()
    assert here.records["helper#21"]["status"] == "todo" and here.gate.db.rows("select 1 from messages where state = 'waiting'")
    assert here.move("back") and any("They were dropped" in x for x in here.said)
    here.connected = True
    here.settle()
    got = here.live.db.rows("select p.text from progress p join items i on i.id = p.item_id where i.external_id = 'second#3' order by p.id")
    assert [x["text"] for x in got if x["text"].startswith("Stuck")] == [f"Stuck {n}." for n in range(14)]
    assert here.records["helper#21"]["status"] == "done"


def test_an_item_that_changes_hands_after_the_switch_stays_one(here):
    assert here.move("switch")
    n = len(here.records)
    [task] = here.live.db.rows("select task_id from items where external_id = 'helper#1'")
    here.w.item(1, "Third")
    here.run()
    assert len(here.records) == n and "third#1" in here.records and "helper#1" not in here.records
    assert here.live.db.rows("select task_id from items where external_id = 'third#1'") == [task]
    here.move("back")
    assert "third#1" in here.records and len(here.records) == n


def test_an_outcome_reaches_the_page_of_the_task(here):
    assert here.move("switch")
    c = here.give()
    here.run()
    here.w.event(1, text=f"Test added.\n\n[loopboard {c}]")
    here.run()
    assert here.state(c) == "acted"
    assert here.live.db.rows("select kind, reply from source_messages where command = ?", c) == [{"kind": "comment", "reply": "Test added."}]
