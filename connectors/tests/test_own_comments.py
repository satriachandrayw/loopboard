"""The owner's own comments and answers on an Orca item (GitHub issue #9, `[orca] send_own_comments`): with the switch
on, beside the bot's lines, his comments ride as `human:<owner>` lines, and an answer to a question reads as the
answer he gave with the codes it answers. Off, the payloads and the cache are what they were."""
import json

import pytest

from loopboard_connectors import orca
from loopboard_connectors.cli import ConfigError
from test_orca import ALIASES, NOW, REPOS, by_id, event, open_item, progress_cli

C1 = "chat-1"


def ocollect(run, tmp_path=None, progress=True, own=True):
    return orca.collect(run, cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS, aliases=ALIASES,
                        cache=(tmp_path / "cache.json") if tmp_path else None, closed_days=0, now=NOW,
                        git_remote=lambda path: None, progress=progress, own=own)


def ask(n, *prompts, chat=C1):
    """A bot question as Orca stores it: the text, and the structured ask."""
    text = "\n\n".join(f"{p}\n   - Yes (recommended)\n   - Hold" for p in prompts)
    return event(n, text=text, chat=chat,
                 ask={"questions": [{"prompt": p, "options": [{"label": "Yes"}, {"label": "Hold"}]} for p in prompts]})


def answer(n, text, to):
    return event(n, actor="owner", text=text, requestId="req-1", answers=f"e{to}")


def lines(item):
    return item.to_payload().get("progress") or []


# --- the answer he gave, not the event wrapper ---

@pytest.mark.parametrize("text,codes,want", [
    ("Release", ["D-12"], [("Release (D-12)", "D-12")]),
    ("Push the fix now? (D-1) → Push now\nRelease the text fix? (D-2) → Release", [],
     [("Push now (D-1)", "D-1"), ("Release (D-2)", "D-2")]),
    ("Run the pass? [D-3] → Too expensive. Any other model?\nKeep it? [D-4] → Hold", [],
     [("Too expensive. (D-3)", "D-3"), ("Hold (D-4)", "D-4")]),
    ("How about the gateway? Btw what is the cost?", ["D-5"], [("How about the gateway? (D-5)", "D-5")]),
    ("Yes to both", ["D-5", "D-6"], [("Yes to both (D-5, D-6)", None)]),
    ("Show it as a card", [], [("Show it as a card", None)]),
    ("Pick one (D-6) → **Cards**, see https://x.test/a", [], [("Cards, see (D-6)", "D-6")]),
])
def test_answer_parts(text, codes, want):
    assert orca.answer_parts(text, codes) == want


def test_answer_parts_is_empty_when_nothing_is_left():
    assert orca.answer_parts("https://x.test/only", ["D-1"]) == []
    assert orca.answer_parts("", []) == []
    assert orca.answer_parts(None, []) == []


def test_a_long_answer_keeps_its_code():
    (text, code), = orca.answer_parts("Pick? (D-9) → " + "word " * 60, [])
    assert text.endswith("(D-9)") and len(text) <= 140 and code == "D-9"


def test_one_line_per_question_answered():
    shows = {21: [ask(1, "Push the fix now? (D-1)", "Release the text fix? (D-2)"),
                  answer(2, "Push the fix now? (D-1) → Push now\nRelease the text fix? (D-2) → Release", to=1)]}
    item = by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"]
    assert [(ln["ref"], ln["text"]) for ln in lines(item) if ln["by"] == "human:owner"] == [
        ("answer:e2:D-2", "Release (D-2)"), ("answer:e2:D-1", "Push now (D-1)")]


# --- the lines ---

def test_owner_answers_and_comments_ride_beside_the_bot_lines():
    shows = {21: [ask(1, "Push the fix now? (D-12)"), event(2, text="Queued."),
                  answer(3, "Yes", to=1),
                  event(4, actor="owner", text="Also check the phone view.\n\nMore words."),
                  event(5, actor="owner", kind="status", **{"from": "waiting", "to": "planned"})]}
    item = by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"]
    got = [(ln["ref"], ln["by"], ln["kind"], ln["text"]) for ln in lines(item)]
    assert got == [("e4", "human:owner", "comment", "Also check the phone view."),
                   ("answer:e3", "human:owner", "comment", "Yes (D-12)"),
                   ("e2", "Helper", "comment", "Queued."),
                   ("e1", "Helper", "comment", "Push the fix now?")]


def test_an_answer_to_a_question_read_on_an_earlier_sync_keeps_its_codes(tmp_path):
    """The question was read on one sync, the answer comes on the next (read from the cursor on): the codes of the
    questions kept in the cache name it."""
    evs = [event(1, text="Queued."), ask(2, "Release the label? (D-40)")]
    shows = {21: evs}
    ocollect(progress_cli([open_item()], shows), tmp_path)
    evs.append(answer(3, "Release", to=2))
    calls = []
    item = by_id(ocollect(progress_cli([open_item(lastActivityAt=1799999000000)], shows, calls),
                          tmp_path))["helper#21"]
    assert [c for c in calls if c[:3] == ["bot", "item", "show"]] == [
        ["bot", "item", "show", "21", "--after", "e2", "--json"]]
    assert lines(item)[0] == {"ref": "answer:e3", "at": orca._iso(1799990000003), "by": "human:owner",
                              "kind": "comment", "text": "Release (D-40)"}


def test_newest_five_of_each_so_his_lines_are_never_crowded_out():
    shows = {21: [answer(n, f"Answer {n}", to=0) for n in range(1, 8)]
             + [event(n, text=f"Bot line {n}.") for n in range(10, 17)]}
    got = lines(by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"])
    assert len(got) == 10
    assert [ln["ref"] for ln in got if ln["by"] == "Helper"] == ["e16", "e15", "e14", "e13", "e12"]
    assert [ln["ref"] for ln in got if ln["by"] == "human:owner"] == [f"answer:e{n}" for n in range(7, 2, -1)]
    assert [ln["at"] for ln in got] == sorted((ln["at"] for ln in got), reverse=True)


def test_owner_codes_never_become_asked_codes():
    shows = {21: [ask(1, "Push? (D-7)"), answer(2, "Yes, and D-99 next", to=1)]}
    item = by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"]
    assert item.asked_codes == [{"code": "D-7", "chat": C1}]


# --- the cache: a quiet sync stays quiet ---

def test_quiet_sync_reads_nothing_and_sends_the_same_lines(tmp_path):
    shows = {21: [ask(1, "Push? (D-7)"), answer(2, "Yes", to=1)]}
    first = by_id(ocollect(progress_cli([open_item()], shows), tmp_path))["helper#21"]
    calls = []
    again = by_id(ocollect(progress_cli([open_item()], shows, calls), tmp_path))["helper#21"]
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]
    assert lines(again) == lines(first)


def test_switching_on_reads_each_history_once(tmp_path):
    """A cache kept with the switch off reads the item's whole history once when it goes on, then never again
    while nothing moves."""
    shows = {21: [ask(1, "Push? (D-7)"), answer(2, "Yes", to=1), event(3, text="Pushed.")]}
    ocollect(progress_cli([open_item()], shows), tmp_path, own=False)
    calls = []
    item = by_id(ocollect(progress_cli([open_item()], shows, calls), tmp_path))["helper#21"]
    assert [c for c in calls if c[:3] == ["bot", "item", "show"]][0] == ["bot", "item", "show", "21", "--json"]
    assert [ln["ref"] for ln in lines(item)] == ["e3", "answer:e2", "e1"]
    calls.clear()
    ocollect(progress_cli([open_item()], shows, calls), tmp_path)
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]


# --- off: byte for byte ---

def test_off_payloads_and_cache_are_as_before(tmp_path):
    shows = {21: [ask(1, "Push? (D-7)"), answer(2, "Yes", to=1), event(3, actor="owner", text="Mine."),
                  event(4, text="Pushed.")]}
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    before = orca.collect(progress_cli([open_item()], shows), cli="orca", bot="Helper", prefix="helper",
                          human="owner", repos=REPOS, aliases=ALIASES, cache=tmp_path / "a" / "cache.json",
                          closed_days=0, now=NOW, git_remote=lambda path: None, progress=True)
    off = ocollect(progress_cli([open_item()], shows), tmp_path / "b", own=False)
    assert [json.dumps(i.to_payload()) for i in off] == [json.dumps(i.to_payload()) for i in before]
    assert (tmp_path / "b" / "cache.json").read_text() == (tmp_path / "a" / "cache.json").read_text()
    assert "human:owner" not in json.dumps([i.to_payload() for i in off])


def test_own_needs_progress():
    shows = {21: [answer(1, "Yes", to=0)]}
    item = by_id(ocollect(progress_cli([open_item()], shows), progress=False))["helper#21"]
    assert "progress" not in item.to_payload()


def test_cli_switch_needs_send_progress(tmp_path):
    from loopboard_connectors import cli
    cfg = {"orca": {"bot": "Helper", "send_own_comments": True}}
    with pytest.raises(ConfigError, match="send_own_comments needs send_progress"):
        cli._orca_config(cfg, tmp_path / "c.toml", type("A", (), {"closed_days": None})())
    with pytest.raises(ConfigError, match="must be true or false"):
        cli._orca_config({"orca": {"bot": "Helper", "send_own_comments": "yes"}}, tmp_path / "c.toml",
                         type("A", (), {"closed_days": None})())
    on = cli._orca_config({"orca": {"bot": "Helper", "send_progress": True, "send_own_comments": True}},
                          tmp_path / "c.toml", type("A", (), {"closed_days": None})())
    assert on["own"] is True
    assert cli._orca_config({"orca": {"bot": "Helper"}}, tmp_path / "c.toml",
                            type("A", (), {"closed_days": None})())["own"] is False


def test_a_message_he_sent_from_the_board_is_no_comment_as_well():
    """The connector for the gateway put it on the item with its mark; after a way back this one reads it again."""
    shows = {21: [event(1, actor="owner", text="The owner writes:\n\nAdd a test.\n\n[loopboard m_1a]"), event(2, actor="owner", text="Keep the header.")]}
    assert [ln["text"] for ln in lines(by_id(ocollect(progress_cli([open_item()], shows)))["helper#21"])] == ["Keep the header."]
