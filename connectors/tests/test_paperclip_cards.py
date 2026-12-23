"""Question cards and assignments of Paperclip issues (`[paperclip] questions = true`; loopboard#5, #4)."""
import json

import pytest

from loopboard_connectors import paperclip, paperclip_cards
from loopboard_connectors.contract import SourceError
from test_paperclip import BOOT, C, NOW, Board, Poster, by_id, cfg, collect, created, iid, run, summary, updated

HIM, OTHER = "user-owner", "user-other"
LATER = "2027-01-15T07:30:00.000Z"


def cid(n):
    return f"{n:08x}-0000-4000-8000-000000000000"


def confirm(n=1, status="pending", payload=None, **over):
    return {"id": cid(n), "kind": "request_confirmation", "status": status, "title": "Merge PR #7",
            "summary": "QA approved it.", "createdAt": "2027-01-15T06:00:00.000Z",
            "payload": {"version": 1, "prompt": "Did you merge PR #7?", "acceptLabel": "Yes, merged",
                        "rejectLabel": "Not yet", **(payload or {})}, **over}


class Cards(Board):
    """A Board whose chat bootstrap also carries each issue's cards, assigned person and status."""

    def __init__(self, rows, cards=None, user=None, status=None, refuse=()):
        super().__init__(rows, {int(r["entityId"][-4:]): None for r in rows})
        self.cards, self.user, self.status = cards or {}, user or {}, status or {}
        self.refuse = {iid(n) for n in refuse}

    def __call__(self, path, query):
        data = super().__call__(path, query)
        if path == BOOT:
            if self.refuse & set(query["ids"].split(",")):
                raise SourceError("Paperclip request failed (HTTP 403)")
            for row in data["items"]:
                n = int(row["ref"][-4:])
                row["interactions"] = self.cards.get(n, [])
                row["issue"].update(assigneeUserId=self.user.get(n), status=self.status.get(n, "todo"))
        return data


def ask(board, state=None, **over):
    return collect(board, state=state, **{"questions": True, "human_users": [HIM], **over})


def one(x, **kw):
    ((card,), _) = paperclip_cards.of_issue([x], url="https://p.example.test/issues/OPS-1", known=set(), human="owner",
                                            users=[HIM], names={}, **kw)
    return card


def test_off_by_default():
    board = Cards([created(1)], {1: [confirm()]}, {1: HIM})
    r = collect(board)
    assert board.asked == [] and "cards" not in by_id(r)["OPS-1"].to_payload()
    assert by_id(r)["OPS-1"].waiting_on == "source:paperclip" and "cards" not in r.stats


def test_a_pending_card_goes_with_its_issue_in_the_agents_words():
    r = ask(Cards([created(1)], {1: [confirm()]}))
    (c,) = by_id(r)["OPS-1"].to_payload()["cards"]
    assert c["id"] == cid(1) and c["kind"] == "request_confirmation" and c["question"] == "Merge PR #7"
    assert c["context"] == "Did you merge PR #7?\n\nQA approved it."
    assert c["buttons"] == [{"id": "accept", "label": "Yes, merged"}, {"id": "reject", "label": "Not yet"}]
    assert c["url"] == f"https://paperclip.example.test/OPS/issues/OPS-1#interaction-{cid(1)}"
    assert "does not happen by itself" in c["answer_how"] and "link_only" not in c
    assert len(r.items) == 1 and r.stats["cards"] == 1
    assert "Merge PR #7" not in json.dumps(r.state)  # the state keeps ids only


def test_no_pending_card_is_an_empty_list():
    r = ask(Cards([created(1)], {1: [confirm(status="accepted", result={"outcome": "accepted"})]}))
    p = by_id(r)["OPS-1"].to_payload()
    assert p["cards"] == [] and "settled_cards" not in p  # never sent before, so nothing to settle


@pytest.mark.parametrize("over", [
    {"addresseeAgentId": "a"}, {"addresseeUserId": OTHER}, {"dismissedAt": "2027-01-15T06:30:00.000Z"}])
def test_a_card_that_is_not_his_is_left_out(over):
    assert by_id(ask(Cards([created(1)], {1: [confirm(**over)]})))["OPS-1"].cards == []


def test_a_card_addressed_to_him_is_sent():
    assert len(by_id(ask(Cards([created(1)], {1: [confirm(addresseeUserId=HIM)]})))["OPS-1"].cards) == 1


@pytest.mark.parametrize("grant", ["toolAction", "secretProposal", "connectionAuthorization", "projectGitAuthorization"])
def test_a_card_that_grants_access_is_link_only_and_tells_no_details(grant):
    c = one(confirm(title=None, summary="SECRET-SUMMARY", payload={
        grant: {"toolDisplayName": "Send email", "previewMarkdown": "SECRET-PREVIEW"}, "prompt": "SECRET-PROMPT"}))
    assert c["link_only"] is True and "buttons" not in c and "context" not in c and "SECRET" not in json.dumps(c)
    assert c["question"].startswith("An agent asks") and c["url"].endswith(cid(1))


def test_a_connection_and_an_unknown_kind_are_link_only():
    c = one(confirm(kind="connection_intent", title=None, payload={"serviceName": "Gmail"}))
    assert c["link_only"] and c["question"] == "An agent asks to use Gmail"
    c = one(confirm(kind="suggest_routine", title=None))
    assert c["link_only"] and c["question"] == "An agent has a suggestion for you" and "buttons" not in c


def questions(*qs, **over):
    return confirm(kind="ask_user_questions", title=None, summary=None, payload={"questions": list(qs)}, **over)


Q = {"id": "q1", "prompt": "How long must the test run?", "options": [
    {"id": "a", "label": "Until 20 Jan", "description": "Six weeks."}, {"id": "b", "label": "Stop now"},
    {"id": "t", "label": "Type an answer", "freeText": True}]}


def test_one_question_sends_its_options():
    c = one(questions(Q))
    assert c["question"] == "How long must the test run?"
    assert c["buttons"] == [{"id": "a", "label": "Until 20 Jan"}, {"id": "b", "label": "Stop now"}]
    assert c["context"] == "- Until 20 Jan: Six weeks."


def test_several_questions_on_a_card_are_listed_without_options():
    c = one(questions(Q, {"id": "q2", "prompt": "Who checks it?", "options": []}))
    assert c["question"] == "2 questions, first: How long must the test run?" and c["buttons"] == []
    assert c["context"] == "1. How long must the test run?\n2. Who checks it?"


def test_a_long_prompt_is_cut_in_the_question_and_kept_in_the_context():
    c = one(questions({"id": "q", "prompt": "word " * 100, "options": []}))
    assert len(c["question"]) <= 300 and c["question"].endswith("…") and len(c["context"]) > 400


def test_default_labels_are_the_ones_paperclip_shows():
    c = one(confirm(payload={"acceptLabel": None, "rejectLabel": " "}))
    assert [b["label"] for b in c["buttons"]] == ["Confirm", "Decline"]


@pytest.mark.parametrize("end,want", [
    ({"status": "accepted", "result": {"outcome": "accepted"}}, "Yes, merged"),
    ({"status": "rejected", "result": {"outcome": "rejected", "reason": "CI is red"}}, "Not yet: CI is red"),
    ({"status": "cancelled", "result": {"outcome": "withdrawn", "reason": "head moved"}}, None),
    ({"status": "expired", "result": {"outcome": "issue_closed"}}, None)])
def test_a_card_settled_since_goes_once_with_its_answer(end, want):
    board = Cards([created(1)], {1: [confirm()]})
    first = ask(board)
    board.cards[1] = [confirm(resolvedByUserId=HIM, resolvedAt=LATER, **end)]
    second = ask(board, first.state)
    p = by_id(second)["OPS-1"].to_payload()
    (s,) = p["settled_cards"]
    assert p["cards"] == [] and s["id"] == cid(1) and s.get("answer") == want
    if want:
        assert s["answered_by"] == "human:owner" and s["answered_at"] == 1_799_998_200
    assert by_id(ask(board, second.state))["OPS-1"].settled_cards is None


def test_an_answer_to_a_question_reads_as_its_label():
    x = questions(Q, status="answered", result={"answers": [{"questionId": "q1", "optionIds": ["b"], "otherText": "today"}]})
    assert paperclip_cards.settled(x, human="owner", users=[HIM], names={})["answer"] == "Stop now, today"
    x = questions(Q, status="answered", result={"outcome": "skipped", "answers": []})
    assert "answer" not in paperclip_cards.settled(x, human="owner", users=[HIM], names={})


def test_an_answer_that_closed_the_issue_is_still_sent():
    board = Cards([created(1)], {1: [confirm()]})
    first = ask(board)
    board.rows = [updated(1, LATER, changes={"status": {"from": "todo", "to": "done"}}), *board.rows]
    board.cards[1], board.status[1] = [confirm(status="accepted", resolvedByUserId=HIM)], "done"
    second = ask(board, first.state)
    i = by_id(second)["OPS-1"]
    assert (i.status_category, i.cards, i.settled_cards[0]["answer"]) == ("done", [], "Yes, merged")
    n = len(board.asked)
    ask(board, second.state)
    assert len(board.asked) == n  # closed with nothing left to settle: not read again


def test_a_card_still_pending_on_a_closed_issue_is_not_sent():
    board = Cards([created(1)], {1: [confirm()]}, status={1: "done"})  # closed after the feed was read
    assert by_id(ask(board))["OPS-1"].cards == []


def test_an_issue_assigned_to_him_waits_on_him_until_it_is_given_back():
    board = Cards([created(1, assigneeAgentId=None), created(2)], user={1: HIM, 2: OTHER})
    r = ask(board)
    assert (by_id(r)["OPS-1"].waiting_on, by_id(r)["OPS-2"].waiting_on) == ("human:owner", "source:paperclip")
    assert r.stats["assigned"] == 1
    board.user = {}
    assert by_id(ask(board, r.state))["OPS-1"].waiting_on == "source:paperclip"


def test_a_status_the_feed_missed_is_taken_from_the_issue_itself():
    """The feed's gap swallowed the row that closed OPS-1: read as still open and assigned to him, it would sit in Needs
    you for good. The issue as Paperclip has it now wins, and it counts as closed from now, so the board hears of it."""
    board = Cards([created(1), created(2)], {1: [confirm()]}, user={1: HIM})
    first = ask(board, now=NOW - 30 * 86400)
    board.status = {1: "done", 2: "in_progress"}
    r = ask(board, first.state)
    one_, two = by_id(r)["OPS-1"], by_id(r)["OPS-2"]
    assert (one_.status_category, one_.waiting_on, one_.cards) == ("done", None, [])
    assert two.status_category == "in_progress" and r.stats["status_corrected"] == 2
    assert r.state["issues"][iid(1)]["closed_at"] == NOW
    assert ask(board, r.state).stats["status_corrected"] == 0


def test_an_unknown_status_on_the_issue_changes_nothing():
    r = ask(Cards([created(1)], status={1: "parked"}))
    assert by_id(r)["OPS-1"].status_category == "todo" and r.stats["status_corrected"] == 0


def test_a_refused_request_loses_only_its_ten_and_changes_nothing_for_them():
    rows = [created(n, at=f"2027-01-14T08:00:{60 - n:02d}.000Z") for n in range(1, 13)]
    board = Cards(rows, {1: [confirm(1)], 12: [confirm(12)]}, {1: HIM})
    first = ask(board)
    board.refuse = {iid(1)}
    r = ask(board, first.state)
    assert len(r.items) == 12 and r.stats["card_reads_failed"] == 1
    p = by_id(r)["OPS-1"].to_payload()
    assert "cards" not in p and p["waiting_on"] == "human:owner"  # as last known
    assert len(by_id(r)["OPS-12"].cards) == 1
    assert r.state["issues"][iid(1)]["cards"] == [cid(1)]  # still settled later


def test_it_stops_asking_after_two_failures():
    rows = [created(n) for n in range(1, 51)]
    board = Cards(rows, refuse=range(1, 51))
    r = ask(board)
    assert len(board.asked) == paperclip.CARD_FAILS_MAX and len(r.items) == 50


def test_the_cards_read_also_gives_the_text():
    board = Cards([created(1)], {1: [confirm()]})
    board.texts[iid(1)] = "Uploads fail."
    r = ask(board, send_body=True)
    assert len(board.asked) == 1 and by_id(r)["OPS-1"].body == "Uploads fail."


def test_cli_counts_cards_and_a_dry_run_marks_nothing(tmp_path, capsys):
    board, post = Cards([created(1)], {1: [confirm()]}, {1: HIM}), Poster()
    config = cfg(tmp_path, questions=True, human_users=[HIM])
    code, out, _ = run(tmp_path, capsys, "--dry-run", get=board, post=post, config=config)
    s = summary(out)
    assert code == 0 and (s["cards"], s["assigned"], s["card_reads_failed"]) == (1, 1, 0) and post.calls == []
    assert run(tmp_path, capsys, get=board, post=post, config=config)[0] == 0
    (item,) = post.calls[0][1]["items"]
    assert item["cards"][0]["question"] == "Merge PR #7" and item["waiting_on"] == "human:owner"


@pytest.mark.parametrize("over,msg", [({"questions": "yes"}, "questions must be true or false"),
                                      ({"human_users": "x"}, "human_users must be a list")])
def test_bad_config(tmp_path, capsys, over, msg):
    code, out, _ = run(tmp_path, capsys, "--dry-run", get=Cards([]), config=cfg(tmp_path, **over))
    assert code == 2 and msg in summary(out)["error"]
