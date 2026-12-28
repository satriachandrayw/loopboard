"""Every comment of an Orca item reaches the board: after a gap of any length and after a failed send (GitHub issue #88),
and for an item a person filed on the board by hand (GitHub issue #89). And an item that another bot of the same computer
may have had names its other ids (GitHub issue #90)."""
import json

import pytest

import test_cli
from loopboard_connectors import cli, orca
from loopboard_connectors.contract import IngestRejected
from loopboard_connectors.runs import PATH
from test_orca import dispatch, event, open_item, progress_cli, raw

NOW = 1_800_000_000
MS = 1799990000000
OLD, NEW = MS - 50_000, MS + 50_000


def loose(number=31, **over):
    """An item with nothing that names a project."""
    return raw(**{"number": number, "status": "in_progress", "owner": {"name": "Helper"}, **over})


class Board:
    """What the board keeps of the lines, in the order it gets them. `filed`: the items a person put on a task."""

    def __init__(self, filed=(), knows=True):
        self.filed, self.knows, self.lines, self.bodies = set(filed), knows, [], []
        self.fail_on: int | None = None  # the request that fails, counted from 1
        self.refuse: set[str] = set()
        self.status, self.asked = 400, 0

    def __call__(self, url, body, headers):
        body = json.loads(body)
        if url.endswith(PATH):
            return {}
        if not body["items"]:  # the question a first run asks
            self.asked += 1
            return {"accepted": 0, **({"on_task": []} if self.knows else {})}
        self.bodies.append(body)
        if self.fail_on == len(self.bodies):
            raise IngestRejected(self.status, "x")
        if bad := self.refuse & {i["external_id"] for i in body["items"]}:
            raise IngestRejected(422, "x", f"title: not accepted ({sorted(bad)[0]})")
        for i in body["items"]:
            lines = i.get("progress") or []
            assert len(lines) <= 10
            for ln in reversed(lines):
                if (i["external_id"], ln["ref"]) not in self.lines:
                    self.lines.append((i["external_id"], ln["ref"]))
        out = {"accepted": len(body["items"])}
        if self.knows:
            out["on_task"] = sorted({i["external_id"] for i in body["items"]
                                     if i.get("own_task") and (i.get("project_key") or i["external_id"] in self.filed)})
        return out

    def refs(self, ext="helper#21"):
        return [r for e, r in self.lines if e == ext]


class World:
    def __init__(self, tmp_path, items, shows, board=None, extra="send_progress = true\nsend_own_comments = true\n"):
        self.dir, self.items, self.shows, self.board, self.calls = tmp_path, items, shows, board or Board(), []
        self.extra, self.bots = extra, [{"name": "Helper"}, {"name": "Second Bot"}]

    def run_cli(self, argv):
        if argv[1:] == ["bot", "list", "--json"]:
            self.calls.append(argv[1:])
            if self.bots is None:
                return "not json"
            return json.dumps({"ok": True, "result": {"bots": self.bots}})
        return progress_cli(self.items, self.shows, self.calls)(argv)

    def sync(self, *args):
        self.calls.clear()
        return cli.main(["sync", "orca", "--config", str(test_cli.orca_cfg(self.dir, self.extra)), *args],
                        env={"LB_TOKEN": "lb_x"}, post=self.board, report_post=self.board, run_cli=self.run_cli, now=NOW)

    def read(self):
        return [int(c[3]) for c in self.calls if c[:3] == ["bot", "item", "show"] and "--after" not in c]

    def cache(self):
        return json.loads((self.dir / "orca-cache.json").read_text())


def comments(first, last, at=MS):
    return [event(n, at=at + n, text=f"Line {n}.") for n in range(first, last + 1)]


def refs(first, last):
    return [f"e{n}" for n in range(first, last + 1)]


# --- #88: a gap of any length ---

def test_more_comments_than_fit_in_one_payload_all_arrive_in_order(tmp_path):
    evs = comments(1, 3)
    w = World(tmp_path, [open_item()], {21: evs})
    assert w.sync() == 0 and w.board.refs() == refs(1, 3)
    evs += comments(4, 40)
    evs += [event(41, actor="owner", at=MS + 41, text="Also the phone view.")]
    w.items[0] = open_item(lastActivityAt=NEW)
    assert w.sync() == 0
    assert w.board.refs() == refs(1, 41)
    n = len(w.board.bodies)
    assert w.sync() == 0 and w.board.refs() == refs(1, 41) and len(w.board.bodies) == n + 1


def test_a_new_item_with_many_comments_sends_all_of_them(tmp_path):
    w = World(tmp_path, [open_item()], {21: comments(1, 23)})
    assert w.sync() == 0 and w.board.refs() == refs(1, 23)


@pytest.mark.parametrize("fail_on", [2, 3])
def test_the_cursor_waits_for_a_send_that_failed(tmp_path, capsys, fail_on):
    """Whether the first request of the run failed or a later one."""
    evs = comments(1, 2)
    w = World(tmp_path, [open_item()], {21: evs})
    assert w.sync() == 0
    before = w.cache()
    evs += comments(3, 30)
    w.items[0] = open_item(lastActivityAt=NEW)
    w.board.fail_on = fail_on
    assert w.sync() == 3
    assert w.cache()["progress"] == before["progress"] and w.cache()["since"] == before["since"]
    assert w.sync() == 0 and w.board.refs() == refs(1, 30)


def test_the_cursor_waits_for_an_item_the_board_refused(tmp_path, capsys):
    w = World(tmp_path, [open_item(), open_item(22)], {21: comments(1, 14), 22: comments(15, 17)})
    w.board.refuse = {"helper#21"}
    assert w.sync() == 0
    assert w.board.refs("helper#22") == refs(15, 17) and list(w.cache()["progress"]) == ["22"]
    w.board.refuse = set()
    assert w.sync() == 0 and w.board.refs() == refs(1, 14)


def test_an_item_first_seen_closed_sends_its_comments(tmp_path):
    w = World(tmp_path, [open_item()], {21: comments(1, 1), 22: comments(2, 14)})
    assert w.sync() == 0
    w.items.append(open_item(22, status="done", closedAt=NEW, lastActivityAt=NEW))
    assert w.sync() == 0 and w.board.refs("helper#22") == refs(2, 14)
    assert w.sync() == 0 and w.read() == []


def test_a_cache_of_the_version_before_brings_nothing_old_by_itself(tmp_path):
    """The comments lost earlier come only with --lines-since; one written after the last read still comes."""
    kept = {"last_activity": MS, "last_event": "e1", "lines": [], "asked": [], "own": [], "questions": {}}
    (tmp_path / "orca-cache.json").write_text(json.dumps({"progress": {"21": kept}}))
    late = open_item(22, status="done", lastActivityAt=NEW)
    w = World(tmp_path, [open_item(), late, open_item(23, status="done", lastActivityAt=OLD)],
              {22: [event(5, at=OLD, text="Old."), event(6, at=NEW, text="New.")], 23: comments(2, 3, at=OLD - 9)})
    assert w.sync() == 0
    assert w.read() == [22] and w.board.lines == [("helper#22", "e6")] and w.cache()["since"] == MS


def test_an_item_with_very_many_events_is_read_on_in_the_next_run(tmp_path, monkeypatch):
    monkeypatch.setattr(orca, "MAX_SHOW_PAGES", 2)  # two events a page here
    w = World(tmp_path, [open_item()], {21: comments(1, 7)})
    assert w.sync() == 0 and w.board.refs() == refs(1, 4)
    assert w.sync() == 0 and w.board.refs() == refs(1, 7)
    assert w.sync() == 0 and w.calls[-1][:3] != ["bot", "item", "show"]


# --- #89: filed by hand ---

def test_an_item_filed_by_hand_sends_every_comment_once_it_is_filed(tmp_path):
    w = World(tmp_path, [open_item(), loose()], {21: comments(1, 1), 31: comments(2, 14)})
    assert w.sync() == 0 and w.sync() == 0
    assert w.board.refs("helper#31") == [] and w.read() == []
    w.board.filed = {"helper#31"}
    assert w.sync() == 0  # this answer says that it is filed
    assert w.sync() == 0 and w.board.refs("helper#31") == refs(2, 14)


def test_the_comments_of_an_item_on_no_task_are_never_read(tmp_path):
    w = World(tmp_path, [loose(), loose(32, status="done")], {31: comments(1, 3), 32: comments(4, 5)})
    for _ in range(3):
        assert w.sync() == 0 and w.read() == []
    assert "Line" not in json.dumps(w.board.bodies)


def test_an_older_board_gets_what_it_knows(tmp_path):
    """The Worker before this change says nothing of tasks, and refuses a field it does not know."""
    w = World(tmp_path, [open_item(), loose()], {21: comments(1, 1), 31: comments(2, 3)}, Board({"helper#31"}, knows=False))
    for _ in range(3):
        assert w.sync() == 0 and ["bot", "list", "--json"] not in w.calls
    assert w.board.refs("helper#31") == [] and "former_ids" not in json.dumps(w.board.bodies)


# --- #90: the ids of an item that changed bot ---

def test_each_record_names_the_ids_it_would_have_under_the_other_bots(tmp_path):
    it = open_item(links=[{"kind": "pr", "ref": "acme/app#7"}, dispatch("ctx_w")])
    w = World(tmp_path, [it], {21: comments(1, 1)})
    assert w.sync() == 0  # from the first run on: a new bot may start with items that another one had
    sent = {i["external_id"]: i.get("former_ids") for i in w.board.bodies[-1]["items"]}
    assert sent == {"helper#21": ["second-bot#21"], "helper#21/ctx_w": ["second-bot#21/ctx_w"]}
    assert w.sync() == 0 and w.board.asked == 1  # asked once, then kept


def test_a_list_of_bots_that_cannot_be_read_leaves_the_ones_known(tmp_path):
    w = World(tmp_path, [open_item()], {21: comments(1, 1)})
    w.bots = None
    assert w.sync() == 0 and "former_ids" not in json.dumps(w.board.bodies)
    w.bots = [{"name": "Second Bot"}]
    assert w.sync() == 0
    w.bots = None
    assert w.sync() == 0 and [i["former_ids"] for i in w.board.bodies[-1]["items"]] == [["second-bot#21"]]


def test_a_board_put_back_to_the_version_before_is_sent_no_new_field(tmp_path, capsys):
    """It refuses the whole request, so the run after that leaves the field out."""
    w = World(tmp_path, [open_item()], {21: comments(1, 1)})
    assert w.sync() == 0
    w.board.knows, w.board.refuse = False, {"helper#21"}
    assert w.sync() != 0
    w.board.refuse = set()
    assert w.sync() == 0 and "former_ids" not in json.dumps(w.board.bodies[-1])


# --- the comments lost before ---

def lost(tmp_path):
    kept = {"last_activity": MS, "last_event": "e14", "lines": [], "asked": [], "own": [], "questions": {}}
    (tmp_path / "orca-cache.json").write_text(json.dumps({"progress": {"21": kept}, "since": MS, "on_task": ["helper#21", "helper#31"]}))
    return World(tmp_path, [open_item(), loose(lastActivityAt=OLD), loose(32)],
                 {21: comments(1, 3, at=OLD) + comments(4, 14), 31: comments(15, 16, at=OLD - 100), 32: comments(17, 18)},
                 Board({"helper#31"}))


def test_lost_comments_are_counted_without_sending_anything(tmp_path, capsys):
    w = lost(tmp_path)
    before = (tmp_path / "orca-cache.json").read_text()
    have = tmp_path / "have.json"
    have.write_text(json.dumps([{"external_id": "helper#21", "ref": r} for r in refs(10, 14)]))
    day = orca._iso(OLD - 1000)
    assert w.sync("--lines-since", day, "--on-board", str(have), "--dry-run") == 0
    s = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert s["lines_to_add"] == {"total": 11, "items": {"helper#21": 9, "helper#31": 2}}
    assert w.board.bodies == [] and (tmp_path / "orca-cache.json").read_text() == before


def test_lost_comments_come_back_only_when_asked_for(tmp_path):
    w = lost(tmp_path)
    assert w.sync() == 0 and w.board.lines == []
    assert w.sync("--lines-since", orca._iso(OLD - 1000)) == 0
    assert w.board.refs() == refs(1, 14) and w.board.refs("helper#31") == refs(15, 16) and w.board.refs("helper#32") == []


@pytest.mark.parametrize("args,extra", [(["--lines-since", "soon"], "send_progress = true\n"), (["--lines-since", "2026-12-21"], ""),
                                        (["--on-board", "x.json"], "send_progress = true\n"),
                                        (["--lines-since", "2026-12-21", "--on-board", "none.json"], "send_progress = true\n")])
def test_a_wrong_call_reads_nothing(tmp_path, capsys, args, extra):
    w = World(tmp_path, [open_item()], {21: comments(1, 1)}, extra=extra)
    assert w.sync(*args) == 2 and w.calls == [] and w.board.bodies == []
