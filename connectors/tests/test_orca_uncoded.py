"""A question asked on an item without its code rides as `uncoded_asks` (loopboard#108, `[orca] send_uncoded`)."""
import pytest

from loopboard_connectors import cli, orca
from loopboard_connectors.cli import ConfigError
from test_orca import ALIASES, NOW, REPOS, by_id, open_item, progress_cli
from test_own_comments import C1, answer, ask

AT = 1799990000


def collect(shows, tmp_path=None, uncoded=True, now=NOW, **item):
    got = orca.collect(progress_cli([open_item(**item)], shows), cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS,
                       aliases=ALIASES, cache=(tmp_path / "c.json") if tmp_path else None, closed_days=0, now=now,
                       git_remote=lambda p: None, progress=True, own=True, answers=True, uncoded=uncoded)
    return by_id(got)["helper#21"].to_payload().get("uncoded_asks")


def test_each_uncoded_question_rides_with_its_choices_and_answer():
    shows = {21: [ask(1, "Push it?"), answer(2, "Yes", to=1), ask(3, "Coded? (D-4)"),
                  ask(5, "First?", "Second?"), answer(6, "First? → Hold\nSecond? → Yes → later", to=5)]}
    got = collect(shows)
    assert [(a["ref"], a["chat"], a["at"], a["options"]) for a in got] == [
        (r, C1, AT, ["Yes", "Hold"]) for r in ("e1", "e5:0", "e5:1")]
    assert [(a["answer"]["text"], a["answer"]["ref"]) for a in got] == [
        ("Yes", "answer:e2"), ("Hold", "answer:e6:0"), ("Yes → later", "answer:e6:1")]
    assert not any("prompt" in a or a.get("open") for a in got)


def test_the_one_the_item_waits_on_is_open_however_old():
    shows = {21: [ask(1, "Push it?")]}
    q = {"text": "Push it?"}
    (a,) = collect(shows, status="needs_you", question=q, now=NOW + 30 * 86400)
    assert a["open"] is True
    assert collect(shows, now=NOW + 30 * 86400) is None


def test_an_answer_read_on_a_later_sync_finds_its_question(tmp_path):
    shows = {21: [ask(1, "Push it?")]}
    assert "answer" not in collect(shows, tmp_path)[0]
    shows[21].append(answer(2, "Hold", to=1))
    assert collect(shows, tmp_path, lastActivityAt=1799999000000)[0]["answer"]["text"] == "Hold"


def test_off_sends_nothing_new(tmp_path):
    assert collect({21: [ask(1, "Push it?")]}, tmp_path, uncoded=False) is None
    assert "uncoded" not in (tmp_path / "c.json").read_text()


def test_the_switch_needs_send_answers(tmp_path):
    args = type("A", (), {"closed_days": None})()
    base = {"bot": "Helper", "send_progress": True, "send_own_comments": True, "send_uncoded": True}
    with pytest.raises(ConfigError, match="send_uncoded needs send_answers"):
        cli._orca_config({"orca": base}, tmp_path / "c.toml", args)
    assert cli._orca_config({"orca": {**base, "send_answers": True}}, tmp_path / "c.toml", args)["uncoded"] is True
