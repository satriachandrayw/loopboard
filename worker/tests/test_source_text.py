"""A task's goal, description and done when, read from its source's own text (GitHub issue body, Kanban
card body, Orca item description and done-means)."""
from loopboard.source_text import DESCRIPTION_MAX, DONE_WHEN_MAX, GOAL_MAX, task_text

FILING_RULE_BODY = """Owner, 14 Dec 2026: "useless Next step on epic page".

The epic page Next step field is mostly empty or generic. It shows the epic's own text.

Done when: the epic page shows a next step derived from its open tasks or hides the field; tests pass.
"""


def test_filing_rule_issue_body():
    t = task_text(FILING_RULE_BODY)
    assert t["goal"] == "The epic page Next step field is mostly empty or generic."
    assert t["done_when"] == "the epic page shows a next step derived from its open tasks or hides the field; tests pass."
    assert t["description"] == ('Owner, 14 Dec 2026: "useless Next step on epic page".\n\n'
                                "The epic page Next step field is mostly empty or generic. It shows the epic's own text.")


def test_part_of_line_is_not_the_goal():
    body = "Part of LOOPBOARD-14 (release 2), which was marked done.\n\nToday the connector reads only agents.\n"
    assert task_text(body)["goal"] == "Today the connector reads only agents."


def test_markdown_sections():
    body = ("# [DEMO-5] Card title\n\n- Lane: coder. Base: main.\n\n## Review round 1\n\nKeep the commit.\n\n"
            "## Goal\n\nMake the sweep read every court. More words here.\n\n## Why\n\nIt failed.\n\n"
            "## Done when\n\n- the court is read\n- tests pass\n\n## Notes\n\nNone.\n")
    t = task_text(body)
    assert t["goal"] == "Make the sweep read every court."
    assert t["done_when"] == "- the court is read\n- tests pass"
    assert "## Done when" not in t["description"] and "## Notes\n\nNone." in t["description"]


def test_acceptance_criteria_heading_and_bold_label():
    assert task_text("Fix it.\n\n### Acceptance criteria\n1. one\n2. two\n")["done_when"] == "1. one\n2. two"
    assert task_text("Fix it.\n\n**Done when:** it works.\n")["done_when"] == "it works."


def test_done_when_label_takes_the_list_below_it():
    t = task_text("Fix the login.\n\nDone when:\n- a user signs in\n- tests pass\n\nMore notes.")
    assert t["done_when"] == "- a user signs in\n- tests pass"
    assert t["description"] == "Fix the login.\n\nMore notes."


def test_checkboxes_in_a_criteria_section_lose_their_marker():
    t = task_text("Fix.\n\n## Acceptance Criteria\n\n- [ ] admin can enable it\n- [x] tests pass\n* plain one")
    assert t["done_when"] == "- admin can enable it\n- tests pass\n* plain one"


def test_send_back_sections_are_not_the_goal():
    body = ("## SEND-BACK ROUND 1: do these now\n\nRead the newest comment and fix it.\n\n"
            "## Fix round 2\n\nAlso this.\n\n# Card title\n\nShip the stalled rule for planned work.")
    assert task_text(body)["goal"] == "Ship the stalled rule for planned work."


def test_a_numbered_list_is_not_a_sentence():
    assert task_text("Required:\n1. Fix the parser.\n2. Ship it.\n\nThe parser drops rows. Badly.")["goal"] == \
        "The parser drops rows."
    assert task_text("Fix step 2. Then ship.")["goal"] == "Fix step 2."


def test_label_lines_before_prose_are_skipped():
    body = "Title: [DEMO-E1] Phone editor\nStatus: blocked.\nKeep the phone layout in landscape. More."
    assert task_text(body)["goal"] == "Keep the phone layout in landscape."
    body = "**Status:** blocked.\n\n**1.** Fix it first.\n\nLedger: JSONL file\n```json\n{\"a\": 1}\n```\n\nShip the ledger."
    assert task_text(body)["goal"] == "Ship the ledger."


def test_checklist_is_the_criteria_without_a_done_when():
    t = task_text("Clean the cache.\n\n- [ ] old rows gone\n- [x] job runs nightly\n")
    assert t["done_when"] == "- old rows gone\n- job runs nightly"
    assert t["goal"] == "Clean the cache."


def test_summary_label_is_the_goal():
    body = "# Title\n\n- Lane: coder.\n- Summary: a connector pushes one item per follow-up. It runs hourly.\n\nSome prose."
    assert task_text(body)["goal"] == "a connector pushes one item per follow-up."


def test_orca_done_means_wins_and_description_stays_whole():
    t = task_text("Add retries to the uploader. Done when: never mind.", done_means="Uploads retry 3 times")
    assert t == {"goal": "Add retries to the uploader.", "description": "Add retries to the uploader. Done when: never mind.",
                 "done_when": "Uploads retry 3 times"}


def test_done_means_alone():
    assert task_text(None, done_means="  It ships ") == {"goal": None, "description": None, "done_when": "It ships"}


def test_nothing_usable():
    assert task_text(None) is None
    assert task_text("   \n\n ") is None
    assert task_text("Created from https://github.com/o/r/issues/3") is None  # an old connector's default


def test_abbreviation_does_not_end_the_goal():
    assert task_text("Cut costs, e.g. cache reads. Then ship.")["goal"] == "Cut costs, e.g. cache reads."


def test_limits():
    long = "word " * 600
    t = task_text(f"{long}.\n\nDone when: {'x ' * 200}")
    assert len(t["goal"]) <= GOAL_MAX and t["goal"].endswith("…")
    assert len(t["description"]) <= DESCRIPTION_MAX and t["description"].endswith("…")
    assert len(t["done_when"]) <= DONE_WHEN_MAX and t["done_when"].endswith("…")
    lines = "\n".join(f"- criterion number {i} that is fairly long" for i in range(20))
    dw = task_text(f"Fix.\n\n## Done when\n{lines}")["done_when"]
    assert len(dw) <= DONE_WHEN_MAX and dw.splitlines()[-1] == "- …" and dw.startswith("- criterion number 0")


def test_crlf_and_blank_runs():
    t = task_text("First line.\r\n\r\n\r\n\r\nSecond.\r\n")
    assert t["description"] == "First line.\n\nSecond."
