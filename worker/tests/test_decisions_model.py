import itertools

import pytest

from loopboard import decisions as dec


def test_constants_pinned():
    assert (dec.OPTIONS_MAX, dec.OPTION_MAX, dec.TEXT_MAX) == (6, 80, 300)
    assert dec.INGEST_STATUSES == ("open", "answered", "done", "failed", "moot", "expired", "dropped")
    assert "picked_up" in dec.DECISION_STATUSES and "picked_up" not in dec.INGEST_STATUSES
    assert dec.ANSWERED_VIA == ("loopboard", "telegram")
    assert set(dec.LINK_HOW) == {"task", "text", "card_id", "pr", "tracker_key", "project", "manual", "none"}


LEGAL = {("open", "answered"), ("open", "moot"), ("open", "expired"), ("open", "dropped"),
         ("answered", "done"), ("answered", "failed"), ("answered", "picked_up"),
         ("picked_up", "done"), ("picked_up", "failed"),
         # an unanswered close reopens (the asker's ledger reopened a wrong close)
         ("moot", "open"), ("expired", "open"), ("dropped", "open")}


@pytest.mark.parametrize("pair", sorted(LEGAL))
def test_every_legal_transition(pair):
    assert dec.transition(*pair)[0] is True


def test_every_other_move_is_refused():
    for cur, new in itertools.product(dec.DECISION_STATUSES, repeat=2):
        if (cur, new) in LEGAL or cur == new:
            continue
        ok, reason = dec.transition(cur, new)
        assert ok is False and reason, (cur, new)


def test_staying_put_is_fine_and_terminal_rows_are_final():
    for s in dec.DECISION_STATUSES:
        assert dec.transition(s, s)[0] is True
    for t in dec.TERMINAL:
        for other in dec.DECISION_STATUSES:
            assert dec.transition(t, other)[0] is (other == t or (t in dec.REOPENABLE and other == "open"))
    assert dec.REOPENABLE == ("moot", "expired", "dropped")
    assert dec.transition("moot", "answered") == (False, "moot is final")
    assert dec.transition("open", "nonsense")[0] is False


KNOWN = {"DEMO-1", "DEMO-2", "DEMO-E1"}


def test_link_step_1_task_argument():
    assert dec.link_for("DEMO-2", "mentions DEMO-1", KNOWN) == ("DEMO-2", "task")
    assert dec.link_for("DEMO-E1", "", KNOWN) == ("DEMO-E1", "task")


def test_link_step_2_exactly_one_key_in_text():
    assert dec.link_for(None, "Ship DEMO-1 now?", KNOWN) == ("DEMO-1", "text")
    assert dec.link_for(None, "DEMO-1 and DEMO-1 again", KNOWN) == ("DEMO-1", "text")
    assert dec.link_for("DEMO-9", "Ship DEMO-E1?", KNOWN) == ("DEMO-E1", "text")  # unknown argument: next step


def test_link_two_matches_or_unknown_keys_are_no_match():
    assert dec.link_for(None, "DEMO-1 or DEMO-2?", KNOWN) == (None, "none")
    assert dec.link_for(None, "OTHER-7 only", KNOWN) == (None, "none")
    assert dec.link_for("OTHER-7", "", KNOWN) == (None, "none")
    assert dec.link_for(None, "xDEMO-1 DEMO-12", KNOWN) == (None, "none")  # not whole tokens


def test_text_finders():
    assert dec.card_ids_in("see t_0123abcd and t_0123abcd, not t_0123abc") == ["t_0123abcd"]
    assert dec.pr_numbers_in("PR #12 or #7, repo#8") == ["12", "7", "8"]
    assert dec.keys_in("ABC-123, DEMO-E1 abc-1") == ["ABC-123", "DEMO-E1"]


@pytest.mark.parametrize("target", ["thread", "kanban:t_0123abcd", "paperclip:abc-1", "github:owner/repo#12"])
def test_target_grammar_accepts(target):
    assert dec.valid_target(target)


@pytest.mark.parametrize("target", ["", "Thread", "kanban:", "kanban:a b", "github:owner#1", "github:o/r#x",
                                    "email:x", "thread\n", None, 5])
def test_target_grammar_refuses(target):
    assert not dec.valid_target(target)


def test_default_target():
    kb = {"source": "kanban", "external_id": "t_0123abcd"}
    gh = {"source": "github", "external_id": "owner/repo#12"}
    pc = {"source": "paperclip", "external_id": "p-1"}
    assert dec.default_target([kb]) == "kanban:t_0123abcd"
    assert dec.default_target([gh, pc]) == "github:owner/repo#12"
    assert dec.default_target([]) == "thread"
    assert dec.default_target([kb, gh]) == "thread"
    assert dec.default_target([pc]) == "thread"


def test_clean_is_lenient():
    long = "x" * 400
    out, dropped = dec.clean({
        "options": [" a ", "", "  ", long, "b", "c", "d", "e", "f"], "pick": "zz9", "target": "nope",
        "answer": long, "outcome_evidence": long, "answered_by": "robot"})
    assert out["options"] == ["a", "x" * 80, "b", "c", "d", "e"]
    assert out["pick"] is None and out["target"] is None and out["answered_by"] is None
    assert len(out["answer"]) == len(out["outcome_evidence"]) == 300
    # 2 blanks, 1 cut option, 1 option over the limit, pick, target, 2 cut texts, answered_by
    assert dropped == 9


def test_clean_keeps_valid_values():
    out, dropped = dec.clean({"options": ["yes", "no"], "pick": "yes", "target": "thread", "answered_by": "human:owner"})
    assert dropped == 0 and out["pick"] == "yes" and out["answered_by"] == "human:owner"
    assert dec.clean({"options": ["yes"], "pick": "a"})[0]["pick"] == "a"  # an option letter
    assert dec.clean({"answered_by": "agent"})[0]["answered_by"] == "agent"
    assert dec.clean({"answered_by": "human:" + "n" * 100})[1] == 1  # over 100 characters
