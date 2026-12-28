"""Every comment, result and block reason of a card reaches the board once and in order (GitHub issues #92 and #94)."""
import json
import sqlite3

import pytest

from loopboard_connectors import cli, client as client_mod
from loopboard_connectors.contract import earlier_lines, split_key_prefix

T0 = 1_797_000_000


class Rig:
    """A Kanban file, a config, and a board that keeps lines as the Worker does: once per ref, oldest first in a request."""

    def __init__(self, tmp_path):
        self.dir, self.db = tmp_path, sqlite3.connect(tmp_path / "k.db", isolation_level=None)
        self.db.executescript("create table task_events(id integer primary key, task_id, kind, payload, created_at);"
                              "create table task_comments(id integer primary key, task_id, author, body, created_at);")
        (tmp_path / "c.toml").write_text(
            '[loopboard]\nurl = "https://lb.test"\ntoken_env = "T"\n[kanban]\nsend_progress = true\n'
            f'events_db = "{tmp_path / "k.db"}"\n[kanban.tenants]\ndemo = "DEMO"\n')
        self.cards, self.stored, self.last_good, self.old_worker = ["t_1"], {}, None, False
        self.fail_at, self.refuse, self.posts, self.now = None, set(), [], T0

    def comment(self, *texts, card="t_1", gap=0):
        for t in texts:
            self.now += gap
            self.db.execute("insert into task_comments(task_id, author, body, created_at) values (?, 'builder', ?, ?)", (card, t, self.now))
            self.event("commented", {}, card)

    def event(self, kind, payload, card="t_1"):
        self.db.execute("insert into task_events(task_id, kind, payload, created_at) values (?, ?, ?, ?)", (card, kind, json.dumps(payload), self.now))

    def run_cli(self, argv):
        return json.dumps([{"id": c, "title": f"Card {c}", "status": "running", "assignee": "builder", "tenant": "demo",
                            "created_at": T0, "started_at": T0, "completed_at": None} for c in self.cards])

    def post(self, url, body, headers):
        rows = json.loads(body)["items"]
        if rows:
            self.posts.append(rows)
            if self.fail_at and len(self.posts) >= self.fail_at:  # down from this request on
                raise client_mod.IngestRejected(500, "down")
            if any(r["external_id"] in self.refuse for r in rows):
                raise client_mod.IngestRejected(422, "no")
        for r in rows:
            assert len(r.get("progress") or ()) <= 5
            for ln in reversed(r.get("progress") or ()):
                self.stored.setdefault(r["external_id"], {}).setdefault(ln["ref"], (ln["at"], ln["text"]))
        out = {"accepted": len(rows), "created": 0, "updated": len(rows), "skipped_older": 0}
        return out if rows or self.old_worker else {**out, "last_good_at": self.last_good}

    def sync(self, *extra):
        self.posts = []
        return cli.main(["sync", "kanban", "--config", str(self.dir / "c.toml"), *extra], env={"T": "x" * 40}, post=self.post, run_cli=self.run_cli)

    def texts(self, card="t_1"):
        """As the page shows them: by time, and within a second as they were stored."""
        return [t for _, t in sorted(self.stored.get(card, {}).values(), key=lambda x: x[0])]

    def cache(self):
        return self.dir / "kanban-cache.json"


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(client_mod.time, "sleep", lambda s: None)
    return Rig(tmp_path)


def said(n, start=1):
    return [f"Step {i} done." for i in range(start, start + n)]


@pytest.mark.parametrize("gap", [0, 7])
@pytest.mark.parametrize("n", [1, 5, 6, 10, 11, 23])
def test_all_lines_arrive_in_order(rig, n, gap):
    rig.comment(*said(n), gap=gap)
    assert rig.sync() == 0 and rig.texts() == said(n)
    rig.comment(*said(n, n + 1), gap=gap)
    assert rig.sync() == 0 and rig.texts() == said(2 * n)
    rig.sync()
    assert len(rig.posts) == 1  # nothing new: one request, as before


def test_comments_results_and_blocks_of_one_second_keep_their_order(rig):
    rig.comment("One.", "Two.")
    rig.event("blocked", {"kind": "needs_input", "reason": "Which size?"})
    rig.comment("Three.")
    rig.event("completed", {"summary": "Shipped."})
    rig.comment("Four.", "Five.", "Six.")
    rig.sync()
    assert rig.texts() == ["One.", "Two.", "Which size?", "Three.", "Shipped.", "Four.", "Five.", "Six."]


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_a_failed_send_loses_nothing(rig, fail_at):
    rig.sync()
    before = rig.cache().read_text()
    rig.comment(*said(13), gap=60)
    rig.fail_at = fail_at
    assert rig.sync() == 3 and rig.cache().read_text() == before
    rig.fail_at = None
    rig.comment(*said(8, 14), gap=60)
    assert rig.sync() == 0 and rig.texts() == said(21)


def test_a_refused_card_holds_back_only_its_own_lines(rig):
    rig.cards = ["t_1", "t_2"]
    rig.sync()
    rig.comment(*said(8), gap=5)
    rig.comment(*said(8), card="t_2", gap=5)
    rig.refuse = {"t_2"}
    rig.sync()
    assert rig.texts() == said(8) and rig.texts("t_2") == []
    rig.refuse = set()
    rig.sync()
    assert rig.texts("t_2") == said(8)


def test_without_a_place_it_goes_on_from_the_last_good_run(rig):
    rig.comment(*said(9), gap=60)
    rig.now += 7200
    rig.last_good = rig.now
    rig.comment(*said(9, 10), gap=60)
    rig.sync()
    assert rig.texts() == said(9, 10)  # the first nine are from before it: a normal run brings nothing old
    rig.cache().write_text("not json")
    rig.comment(*said(9, 19), gap=60)
    rig.sync()
    assert rig.texts() == said(18, 10)


def test_an_older_worker_gets_the_newest_five_and_no_place_is_kept(rig):
    rig.old_worker = True
    rig.comment(*said(9), gap=60)
    assert rig.sync() == 0 and rig.texts() == said(5, 5) and not rig.cache().exists()


def test_a_dry_run_writes_and_sends_nothing(rig):
    rig.comment(*said(9))
    assert rig.sync("--dry-run") == 0 and rig.posts == [] and not rig.cache().exists()


def test_lost_lines_are_counted_then_brought_back(rig, capsys):
    rig.comment(*said(9), gap=60)
    rig.last_good = rig.now + 7200
    rig.sync()
    assert rig.texts() == said(5, 5)
    board = rig.dir / "board.json"
    board.write_text(json.dumps([{"external_id": c, "ref": ref} for c, lines in rig.stored.items() for ref in lines]))
    capsys.readouterr()
    rig.sync("--dry-run", "--lines-since", "2020-01-01", "--on-board", str(board))
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["lines_to_add"] == {"total": 4, "items": {"t_1": 4}} and rig.texts() == said(5, 5)
    rig.sync("--lines-since", "2020-01-01")
    assert sorted(rig.texts()) == sorted(said(9)) and rig.texts() == said(9)


def test_a_line_older_than_an_earlier_payload_goes_with_it():
    """13 lines of his and one of the bot in the same second: the bot's is among the newest, yet it is the oldest (#94)."""
    fresh = [{"ref": f"e{i}"} for i in range(1, 15)]
    newest = [fresh[0], *fresh[-5:]]
    sent = [ln["ref"] for part in earlier_lines(fresh, newest) for ln in reversed(part)]
    assert sent == [f"e{i}" for i in range(1, 10)]


@pytest.mark.parametrize("title,want", [
    ("[DEMO-1] line one\nline two", (None, "DEMO-1", "line one\nline two")),
    ("[DEMO-E2]\r\nline two", ("DEMO-E2", None, "line two")),
    ("line one\n[DEMO-1] line two", (None, None, "line one\n[DEMO-1] line two")),
])
def test_a_key_is_read_from_a_title_with_a_line_break(title, want):
    assert split_key_prefix(title) == want
