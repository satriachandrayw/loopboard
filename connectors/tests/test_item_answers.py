"""The owner's answers to an Orca item's coded questions (loopboard#58, `[orca] send_answers`): each rides as
`decision_answers` `{code, text, at, by, ref}`, his words whole, so the Worker answers that decision on the board
and the board never asks him again. Off, the payloads and the cache are what they were."""
import json

import pytest

from loopboard_connectors import cli, orca
from loopboard_connectors.cli import ConfigError
from test_orca import ALIASES, NOW, REPOS, by_id, event, open_item, progress_cli
from test_own_comments import answer, ask

LONG = "Prefer to enrich all existing company data, including the no-case ones, and not to noindex anything. " * 3


def ocollect(run, tmp_path=None, answers=True, own=True):
    return orca.collect(run, cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS, aliases=ALIASES,
                        cache=(tmp_path / "cache.json") if tmp_path else None, closed_days=0, now=NOW,
                        git_remote=lambda path: None, progress=True, own=own, answers=answers)


def sent(item):
    return item.to_payload().get("decision_answers")


def test_each_coded_answer_rides_whole_with_its_code():
    """The shape seen live on 21 Dec: one question post with five codes, one answer naming each."""
    shows = {21: [ask(1, "Which direction first? (D-11)", "Case detail for guests? (D-12)", "No-case companies? (D-13)"),
                  answer(2, "Which direction first? (D-11) → a) Place and peers\n"
                            "Case detail for guests? (D-12) → defer, remind me in a week through Orca\n"
                            f"No-case companies? (D-13) → {LONG}", to=1),
                  answer(3, "Yes", to=0)]}  # an answer to a question with no code: nothing to answer
    item = by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"]
    got = sent(item)
    assert [(a["code"], a["ref"], a["by"]) for a in got] == [
        ("D-11", "answer:e2:D-11", "human:owner"), ("D-12", "answer:e2:D-12", "human:owner"),
        ("D-13", "answer:e2:D-13", "human:owner")]
    assert got[1]["text"] == "defer, remind me in a week through Orca"
    assert got[2]["text"] == LONG.strip()  # whole: not the one plain line the progress line shows
    assert got[0]["at"] == (1799990000000 + 2) // 1000
    # the progress lines are unchanged
    assert [ln["text"] for ln in item.to_payload()["progress"] if ln["ref"] == "answer:e2:D-12"] == [
        "defer, remind me in a week through Orca (D-12)"]


def test_an_answer_with_no_arrow_takes_the_questions_one_code():
    shows = {21: [ask(1, "Push card 1? (D-19)"), answer(2, "Yes, push it", to=1),
                  ask(3, "One thing? (D-20)", "Another? (D-21)"), answer(4, "both yes", to=3)]}
    got = sent(by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"])
    assert [(a["code"], a["text"], a["ref"]) for a in got] == [("D-19", "Yes, push it", "answer:e2")]


@pytest.mark.parametrize("prompt", ["After (D-5), push it? (D-9)", "After [D-5], push it? [D-9]", "Move a → b, as in (D-5)? [D-9]"])
def test_a_question_that_cites_an_older_code_is_answered_under_its_own(prompt):
    if "→" not in prompt:
        shows = {21: [ask(1, prompt, "And the docs? (D-10)"), answer(2, f"{prompt} → Yes, see (D-3)\nAnd the docs? (D-10) → Hold", to=1)]}
        got = sent(by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"])
        assert {a["code"]: a["text"] for a in got} == {"D-9": "Yes, see (D-3)", "D-10": "Hold"}
    shows = {21: [ask(1, prompt), answer(2, "Yes", to=1)]}  # one question: no arrow line
    got = sent(by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"])
    assert [(a["code"], a["text"]) for a in got] == [("D-9", "Yes")]


def test_answers_read_on_earlier_syncs_are_kept_and_sent_again(tmp_path):
    """A failed ingest is retried: the cache keeps his newest 20 answers and each sync sends them; the Worker leaves a
    decision already answered as it is."""
    evs = [ask(1, "Release the label? (D-40)"), answer(2, "Release", to=1)]
    shows = {21: evs}
    first = sent(by_id(ocollect(progress_cli([open_item()], shows), tmp_path))["helper#21"])
    evs += [ask(3, "And the docs? (D-41)"), answer(4, "Hold the docs", to=3)]
    calls = []
    item = by_id(ocollect(progress_cli([open_item(lastActivityAt=1799999000000)], shows, calls), tmp_path))["helper#21"]
    assert [c for c in calls if c[:3] == ["bot", "item", "show"]] == [["bot", "item", "show", "21", "--after", "e2",
                                                                       "--json"]]
    assert [a["code"] for a in sent(item)] == ["D-40", "D-41"] and sent(item)[0] == first[0]
    cached = json.loads((tmp_path / "cache.json").read_text())["progress"]["21"]["answers"]
    assert [a["ref"] for a in cached] == ["answer:e2", "answer:e4"]


def test_newest_twenty_are_kept():
    shows = {21: [x for n in range(1, 26) for x in (ask(2 * n, f"Q{n}? (D-{n})"), answer(2 * n + 1, "ok", to=2 * n))]}
    got = sent(by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"])
    assert [a["code"] for a in got] == [f"D-{n}" for n in range(6, 26)]


def test_switching_on_reads_each_history_once(tmp_path):
    shows = {21: [ask(1, "Push? (D-7)"), answer(2, "Yes", to=1)]}
    ocollect(progress_cli([open_item()], shows), tmp_path, answers=False)
    calls = []
    item = by_id(ocollect(progress_cli([open_item()], shows, calls), tmp_path))["helper#21"]
    assert [c for c in calls if c[:3] == ["bot", "item", "show"]][0] == ["bot", "item", "show", "21", "--json"]
    assert [a["code"] for a in sent(item)] == ["D-7"]
    calls.clear()
    ocollect(progress_cli([open_item()], shows, calls), tmp_path)
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]


def test_off_payloads_and_cache_are_as_before(tmp_path):
    shows = {21: [ask(1, "Push? (D-7)"), answer(2, "Yes", to=1), event(3, text="Pushed.")]}
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    before = ocollect(progress_cli([open_item()], shows), tmp_path / "a", answers=False)
    off = ocollect(progress_cli([open_item()], shows), tmp_path / "b", answers=False)
    assert [json.dumps(i.to_payload()) for i in off] == [json.dumps(i.to_payload()) for i in before]
    assert "decision_answers" not in json.dumps([i.to_payload() for i in off])
    assert "answers" not in json.loads((tmp_path / "b" / "cache.json").read_text())["progress"]["21"]
    # and with send_own_comments off, nothing of his is read at all
    assert "decision_answers" not in json.dumps([i.to_payload() for i in
                                                  ocollect(progress_cli([open_item()], shows), own=False)])


def test_cli_switch_needs_send_own_comments(tmp_path):
    args = type("A", (), {"closed_days": None})()
    with pytest.raises(ConfigError, match="send_answers needs send_own_comments"):
        cli._orca_config({"orca": {"bot": "Helper", "send_progress": True, "send_answers": True}},
                         tmp_path / "c.toml", args)
    on = cli._orca_config({"orca": {"bot": "Helper", "send_progress": True, "send_own_comments": True,
                                    "send_answers": True}}, tmp_path / "c.toml", args)
    assert on["answers"] is True
    assert cli._orca_config({"orca": {"bot": "Helper"}}, tmp_path / "c.toml", args)["answers"] is False
