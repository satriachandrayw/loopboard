import json

import pytest

import known
import shake
import stage
import syncing
import talk
from shorten import shorten


@pytest.fixture(scope="module")
def board():
    b = stage.InProcess()
    yield b
    b.close()


@pytest.mark.parametrize("url", ["https://board.example.com/api/ingest", "http://localhost:8787/api/ingest", "http://10.0.0.2:8796/api/ingest",
                                 "http://localhost:8796@board.example.com/api/ingest", "http://x@localhost:8796/"])
def test_it_refuses_any_address_but_its_own_worker(board, url):
    with pytest.raises(stage.NotLocal):
        board.send("GET", url, None, "ui")


def test_a_seed_gives_the_same_case_and_the_same_result(board):
    for kind in (syncing, talk):
        assert kind.make(7) == kind.make(7) != kind.make(8)
        assert kind.run(board, kind.make(7)) == kind.run(board, kind.make(7))


CALM = [{"do": "orca_new", "n": 1, "title": "[DEMO-1] Amber work", "status": "in_progress"},
        {"do": "orca_comment", "n": 1, "count": 7, "gap": 1},
        {"do": "sync", "which": "orca:helper", "fault": "unheard", "at": 1},
        {"do": "orca_move", "n": 1, "bot": "second"},
        {"do": "late", "source": "orca", "back": 0},
        {"do": "orca_status", "n": 1, "status": "done"}]


def test_a_shaken_case_that_ends_right_has_no_finding(board):
    assert syncing.run(board, CALM) == ([], {})


def test_what_the_board_shows_wrong_is_found(board):
    got, w = syncing.play(board, CALM, shaken=True)
    item = got["items"]["orca second#1"]
    assert item["task"] == "DEMO-1" and len(item["lines"]) == 7

    def checks(**change):
        return {f["check"] for f in syncing.judge(CALM, {**got, "items": {"orca second#1": {**item, **change}}}, w)}
    assert checks() == set()
    assert checks(lines=item["lines"][1:]) == {"lines.missing"}
    assert checks(lines=item["lines"][::-1]) == {"lines.order"}
    assert checks(status_category="todo") == {"record.status"}
    assert checks(task="DEMO-2") == {"filing.wrong_task", "filing.not_by_key"}
    assert checks(epic="SITE-E1") == {"filing.wrong_epic"}
    assert {f["check"] for f in syncing.judge(CALM, {**got, "items": {}}, w)} == {"record.missing"}


def test_an_item_filed_by_its_words_while_its_issue_is_on_its_way_is_found(board, monkeypatch):
    """GitHub issue #112: with the wait ended by the issue's arrival, as it was, the case ends on another item's task."""
    from loopboard import issue_links
    orca = {"do": "sync", "which": "orca:helper"}
    steps = [{"do": "orca_new", "n": 1, "title": "Amber basket copper", "status": "in_progress", "links": [["pr", "acme/app#15"]]}, orca,
             {"do": "orca_new", "n": 2, "title": "Amber basket copper", "status": "in_progress", "links": [["issue", "acme/app#6"]]}, orca,
             {"do": "issue_new", "ref": "acme/app#6", "title": "Kettle", "labels": [], "dt": 155}, {"do": "sync", "which": "github-issues"},
             {"do": "cron", "dt": 67}, {**orca, "dt": 13}]
    assert syncing.run(board, steps) == ([], {})
    real = issue_links.waiting_items

    def before(items, *, now):
        seen = {i["external_id"] for i in items if i["source"] == issue_links.SOURCE}
        return real(items, now=now) - {i["id"] for i in items if i["issue_ref"] in seen}
    monkeypatch.setattr(issue_links, "waiting_items", before)
    assert "pair.early" in {f["check"] for f in syncing.run(board, steps)[0]}


def test_random_cases_hold_that_order():
    cases = [[s["do"] for s in syncing.make(seed)] for seed in range(100)]
    assert sum(c[-5:] == ["sync", "issue_new", "sync", "cron", "sync"] for c in cases) >= 5


def test_a_task_left_without_work_is_found(board):
    steps = [{"do": "orca_new", "n": 1, "title": "[SITE-E1] Amber work", "status": "in_progress"},
             {"do": "file", "source": "orca", "n": 1, "how": "task", "to": "DEMO-1"}]
    assert syncing.run(board, steps) == ([], {})
    got, w = syncing.play(board, steps, shaken=True)
    assert got["tasks"][syncing.EMPTY]["status"] == "canceled"
    got["tasks"][syncing.EMPTY]["column"] = "todo"  # as it was left before GitHub issue #96
    assert [f["check"] for f in syncing.judge(steps, got, w)] == ["task.empty"]


def test_half_a_character_pair_must_show_as_its_replacement(board):
    steps = [{"do": "orca_new", "n": 1, "title": "[DEMO-1] Oak", "description": "\ud800"}, {"do": "orca_comment", "n": 1, "text": "Said \ud800", "count": 7}]
    assert syncing.run(board, steps) == ([], {})
    got, w = syncing.play(board, steps, shaken=True)
    lines = next(iter(got["items"].values()))["lines"]
    assert lines[0][1] == "1 of 7: Said \ufffd"
    lines[0][1] = "1 of 7: Said "
    assert "lines.text" in {f["check"] for f in syncing.judge(steps, got, w)}


def test_only_filing_may_depend_on_who_came_first():
    def f(check):
        return {"check": check, "where": "orca helper#1", "shows": 1, "should": 2}
    facts = {"arrived": {}, "closed": {}, "auto": set(), "issues": {}}
    faults, why = known.split([f("order.item.task"), f("order.item.title"), f("state.item.task")], [], facts)
    assert [x["check"] for x in faults] == ["order.item.title", "state.item.task"] and why == {"first come": 1}
    assert all(reason for _, _, reason in known.KNOWN)


def test_an_issue_that_came_too_late_explains_only_where_things_are_filed():
    def f(check):
        return {"check": check, "where": "orca helper#1", "shows": 1, "should": 2}
    facts = {"arrived": {"orca helper#1": 0, "github-issues acme/app#1": known.WAIT}, "issues": {"orca helper#1": {"github-issues acme/app#1"}},
             "closed": {}, "auto": set()}
    faults, why = known.split([f("state.item.task"), f("state.item.title"), f("lines.missing")], [], facts)
    assert [x["check"] for x in faults] == ["state.item.title", "lines.missing"] and why == {"late issue": 1}


def test_a_note_posted_twice_is_found(board, monkeypatch):
    steps = [{"do": "send", "where": "issue 1", "kind": "comment", "text": "Amber please."}, {"do": "deliver", "which": "paper", "fault": None}]
    assert talk.run(board, steps) == ([], {})
    judge = talk.Room.judge

    def doubled(room):
        [note] = [c for c in room.paper.comments[talk.fake_paperclip.iid(1)] if c["clientRequestId"]]
        room.paper.comments[talk.fake_paperclip.iid(1)].append(dict(note))
        return judge(room)
    monkeypatch.setattr(talk.Room, "judge", doubled)
    assert [f["check"] for f in talk.run(board, steps)[0]] == ["message.doubled"]


def test_a_case_is_cut_to_what_it_needs():
    steps = [{"do": "a", "text": "long"}, {"do": "b"}, {"do": "c", "count": 9}, {"do": "d"}]
    assert shorten(steps, lambda s: {"a", "c"} <= {x["do"] for x in s} and any(x.get("count") == 9 for x in s)) == [
        {"do": "a", "text": "Done."}, {"do": "c", "count": 9}]


def test_replay_says_whether_a_saved_case_fails(board, tmp_path, capsys):
    path = tmp_path / "case.json"
    path.write_text(json.dumps([{"seed": "sync:1", "steps": CALM, "sign": "sync lines.missing orca"}]))
    assert shake.main(["replay", str(path), "--in-process"]) == 0
    assert "0 of 1 fail twice" in capsys.readouterr().out


def test_a_record_follows_the_one_the_reader_placed_and_a_key_still_wins(board):
    steps = [{"do": "pr_new", "ref": "acme/app#12", "title": "Oak", "branch": "wt/t_00000001"},
             {"do": "card_new", "n": 1, "title": "Birch", "body": "Falcon jasmine pebble.", "status": "ready"},
             {"do": "sync", "which": "kanban"}, {"do": "read", "fault": "lost"}]
    assert syncing.run(board, steps)[0] == []

    def f(check, where):
        return {"check": check, "where": where, "shows": None, "should": None}
    facts = {"arrived": {}, "closed": {}, "auto": set(), "issues": {}, "read": {"orca helper#1"}}
    faults, why = known.split([f("filing.wrong_epic", "orca helper#1"), f("filing.wrong_epic", "orca helper#12"), f("filing.not_by_key", "orca helper#1"),
                               f("pair.split", "orca helper#1 and its issue"), f("record.status", "orca helper#1")], [], facts)
    assert why == {"the filing reader": 1} and len(faults) == 4
