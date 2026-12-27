"""The comparison: the same input to both, every difference named with its cause, and three days that end by themselves."""
import json
import shutil
import sqlite3
import sys

import compare
import pytest

from .conftest import CONNECTOR, PROJECTS, ROOT, write

LIVE = """import json, sqlite3, sys
db = sqlite3.connect(sys.argv[1]); db.row_factory = sqlite3.Row
open(f"{sys.argv[4]}/{sys.argv[2]}.json", "w").write(json.dumps([dict(r) for r in db.execute(sys.argv[3])]))
"""


@pytest.fixture
def s(tmp_path, wiki, here):
    here.old()
    (tmp_path / "live.py").write_text(LIVE)
    return {"source": "wiki", "label": "Wiki", "days": 3, "every_minutes": 480, "state": str(tmp_path / "state"), "connector": str(CONNECTOR),
            "live": [sys.executable, str(tmp_path / "live.py"), str(tmp_path / "board.db"), "{name}", "{sql}", "{out}"],
            "wiki": {"config": str(tmp_path / "wiki.toml"), "old_code": str(ROOT / "connectors" / "src")}}


def last(s):
    return compare._log(compare.Path(s["state"]))[-1]


def test_three_days(s, here, wiki):
    said, before = [], here.live.db.rows("select * from project_contexts")
    for n in range(12):
        if n == 4:
            write(wiki, "Acme", "second")
            assert here.old() is None
            before = here.live.db.rows("select * from project_contexts")
        said.append(compare.tick(s, 1_000_000 + n * 480 * 60))
    lines = [x for x in said if x]
    assert [n for n, x in enumerate(said) if x] == [3, 6, 9]  # one line a day, and nothing after the third
    assert lines[0] == "Wiki, day 1 of 3: GOOD. Old and new gave the same 5 records in all 3 comparisons. Nothing changed at the source, so no change was tested."
    assert "Changed on the way and followed: ACME." in lines[1]
    assert lines[2].endswith("All days were good: ready for the switch.")
    assert here.live.db.rows("select * from project_contexts") == before  # the live board was only read


def test_every_sort_of_planted_difference_is_found(s):
    compare.tick(s, 1)
    got = compare.prove(s)
    assert len(got) == len(compare.PLANTS) and all(ok for ok, _ in got), got
    assert {sort for sort, *_ in compare.PLANTS} == {"record", "status", "who it waits on", "task", "link", "text"}


def test_a_connector_that_is_wrong_is_found_and_said(s, tmp_path):
    wrong = tmp_path / "wrong"
    shutil.copytree(CONNECTOR, wrong)
    f = wrong / "notes.py"
    f.write_text(f.read_text().replace("LINE_MAX, NAME_MAX, TOPICS_MAX = 600, 300,", "LINE_MAX, NAME_MAX, TOPICS_MAX = 600, 12,"))
    s["connector"], s["every_minutes"] = str(wrong), 1440
    assert compare.tick(s, 1) is None
    [d, *_] = last(s)["differences"]
    assert (d["record"], d["sort"], d["field"], d["cause"]) == ("ACME", "text", "words of Acme - Sales", None)
    assert "Not explained: 5" in compare.words(s) and "NOT KNOWN YET" in compare.words(s)
    line = compare.tick(s, 1 + compare.DAY)
    assert line.startswith("Wiki, day 1 of 3: LOOK. ACME: words of Acme - Sales. And 4 more.")
    s["explained"] = [{"record": k["key"], "why": "a test"} for k in PROJECTS]
    assert "Not explained" not in compare.words(s)


def test_odd_notes_come_out_the_same(s, wiki):
    p = wiki / "projects"
    (p / "Acme.md").write_text("---\na: 1\n---\n\n# Acme\n## Topics\n" + "".join(f"- [[T {n}]]\n" for n in range(40)))
    (p / "Big Shop.md").write_text("# B\n" + "word " * 300 + "\n\n## Topics (all)\n- [[topics/Card - Sales|x]] - y\n* [[a/b]]: " + "z" * 400 + "\n- [[ ]]\n- plain\n")
    (p / "Card.md").write_text("")
    (p / "Desk.md").write_text("no title\r\n\r\n## topics\r\n- [[Desk - Law#x]] \u2013 `a` *b* __c__ [d](e)\r\n")
    (p / "East.md").unlink()
    compare.tick(s, 1)
    e = last(s)
    assert not e["problems"], e
    assert [(d["record"], d["sort"]) for d in e["differences"]] == [("EAST", "record")] and "no page" in e["differences"][0]["cause"]


def test_one_note_that_cannot_be_read_is_a_difference_with_its_cause(s, wiki):
    compare.tick(s, 1)
    (wiki / "projects" / "Acme.md").write_bytes(b"\xff")
    write(wiki, "Desk", "new")
    compare.tick(s, 2)
    e = last(s)
    assert e["skipped"] == [{"id": "ACME", "reason": "Acme.md is not readable text"}] and "DESK" in e["changed"]
    assert all(d["cause"] for d in e["differences"]), e


def test_a_wiki_that_is_away_is_a_failed_run_on_both_sides_and_closes_nothing(s, wiki):
    compare.tick(s, 1)
    wiki.rename(wiki.with_name("away"))
    compare.tick(s, 2)
    e = last(s)
    assert e["records"] == 5 and e["differences"] == [] and len(e["problems"]) == 2


def test_a_live_board_that_cannot_be_read_is_no_comparison_and_the_day_says_so(s):
    s["live"] = ["false"]
    compare.time.sleep, sleep = lambda n: None, compare.time.sleep
    try:
        compare.tick(s, 1)
    finally:
        compare.time.sleep = sleep
    assert "live board could not be read" in last(s)["no_comparison"]
    ok, line = compare.day_line([last(s)], 1, s)
    assert not ok and "NOT ENOUGH. Only 0 of 3" in line


def test_the_live_board_may_be_one_run_behind_but_not_two(s, here, wiki):
    compare.tick(s, 1)
    write(wiki, "Acme", "second")
    compare.tick(s, 2)
    assert [d["cause"] for d in last(s)["live"]] == ["changed since the old script's last run on the live board"]
    here.live.db.rows("update source_runs set last_good_at = last_good_at + 1000")  # it ran, and the change is still not there
    compare.tick(s, 3)
    assert [d["cause"] for d in last(s)["live"]] == [None]
    assert "the live board differs: ACME: summary" in compare.unexplained(json.loads(json.dumps(last(s))), [])


def test_pages_that_go_all_at_once_are_explained_only_for_themselves(s, here, wiki):
    compare.tick(s, 1)
    with sqlite3.connect(compare.Path(s["state"]) / "gateway.db") as db:
        db.execute("update records set at = at - 900000")
    for n in ("Acme", "Card", "Desk"):
        (wiki / "projects" / f"{n}.md").unlink()
    here.old()
    compare.tick(s, 2)
    d = last(s)["differences"]
    assert {x["record"] for x in d} == {"ACME", "CARD", "DESK"} and all("too many records went at once" in x["cause"] for x in d)
    assert compare.explain([compare.Difference("SHOP", "record", "record", None, "there")], {}, {"ACME"}, [])[0].cause is None
