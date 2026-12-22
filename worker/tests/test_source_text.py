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
    assert task_text(None, done_means="  It ships ") == {"goal": "It ships", "description": None, "done_when": "It ships"}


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


RESUMED_CARD = """# Live likeness score after each photo

## Resume note (agent, 3 Jan, rerun)

Your earlier run already finished this card: the commits are in this worktree. Hand them off for review.

Part 1, step 1 of the approved plan.

## Why

Users leave silently when the result drifts from their photo. Today the score runs once a day.

## Build

1. Score each result right after it is made.
"""


def test_resume_note_is_not_the_goal_and_why_is_used():
    t = task_text(RESUMED_CARD)
    assert t["goal"] == "Users leave silently when the result drifts from their photo."
    # The card's own text leads the description; the run note follows it.
    assert t["description"].startswith("# Live likeness score after each photo\n\n## Why\n\nUsers leave")
    assert t["description"].index("## Build") < t["description"].index("## Resume note")


def test_review_rounds_on_top_never_push_the_brief_out_of_the_description():
    rounds = "".join(
        f"## Review round {n} (agent, 2 Jan 2026): DONE\n\nThree items, nothing else.\n\n"
        f"1. {'Fix the return path in the sign-in route. ' * 12}\n\nSame file scope. Write \"not run in lane\" for the "
        "tests.\n\n### A. Production dispatch\n\nPass the original body stream.\n\n" for n in (3, 2, 1))
    body = rounds + "## Owner rulings (agent, 1 Jan 2026)\n\n- The owner picked a.\n\nKeep the old links working.\n\n" \
        "# Bilingual public pages\n\nServe the public pages in English at / and in Indonesian at /id/. Search " \
        "engines then index both."
    assert len(body) > 2000
    t = task_text(body)
    assert t["goal"] == "Serve the public pages in English at / and in Indonesian at /id/."
    assert t["description"].startswith("# Bilingual public pages\n\nServe the public pages in English")
    assert t["description"].index("## Review round 3") < t["description"].index("## Review round 2")
    assert len(t["description"]) <= DESCRIPTION_MAX


def test_owner_rulings_check_fix_and_rerun_notes_are_not_the_goal():
    body = ("## Owner rulings (agent, 29 Nov 2026)\n\nKeep the approved copy exactly as written.\n\n"
            "## Check fix (agent, 29 Nov 2026)\n\nCheck 7 now accepts the escaped test name.\n\n"
            "## Re-run note\n\nCommit abc on this branch is already correct. Re-run the checks.\n\n"
            "## Task\n\nOn the search page with no results, say plainly that nothing was found.")
    assert task_text(body)["goal"] == "On the search page with no results, say plainly that nothing was found."


def test_goal_section_anywhere_wins_over_notes_and_why():
    body = ("## Review round 2\n\nSame file scope.\n\n## Why\n\nThe page lies to people.\n\n"
            "## Goal\n\nStop calling the live search \"coming soon\". More words.")
    assert task_text(body)["goal"] == "Stop calling the live search \"coming soon\"."


def test_why_section_wins_over_an_instruction_before_it():
    body = ("# Rename the length label\n\nRepo: demo. Base: `origin/main`.\n\n"
            "Work in your worktree with your own subagent workflow (TDD: write each test red first). Commit as you "
            "go. Do not push.\n\n## Why\n\nThe report labels the answer as overall length. It asks about the top.")
    assert task_text(body)["goal"] == "The report labels the answer as overall length."


def test_problem_section_when_the_intro_is_only_notes():
    body = ("Repo: demo. Base: main.\n\nWork in your worktree. Do not push.\n\n## Rules\n\nKeep the slug short.\n\n"
            "## Problem\n\nA company's page address changes when its city arrives.")
    assert task_text(body)["goal"] == "A company's page address changes when its city arrives."


def test_a_what_section_wins_over_why_as_issues_write_them():
    body = ("## Why\n\nA barber flagged four cuts we lack. They change how a face looks.\n\n"
            "## What\n\nAdd the four cuts to the catalog, with their aliases.")
    assert task_text(body)["goal"] == "Add the four cuts to the catalog, with their aliases."


def test_why_wins_over_other_sections_anywhere():
    body = ("## Required behaviour\n\nThe hourly check stays. So a new ask goes out within the hour.\n\n"
            "## Why\n\nAsks are reminded too often.")
    assert task_text(body)["goal"] == "Asks are reminded too often."


def test_a_path_alone_is_not_a_goal():
    body = "`/srv/demo/scratch/`.\n\nIn `src/app.ts`:\n\nThe preview page shows the wrong price."
    assert task_text(body)["goal"] == "The preview page shows the wrong price."


def test_a_paragraph_that_opens_with_a_note_to_the_agent_is_skipped_whole():
    body = ("No heavy commands on this machine (the owner's rule). Don't run lint, tests or builds. Write and update "
            "tests; CI runs them.\n\nMake the back button an icon so the header reads at a glance.")
    assert task_text(body)["goal"] == "Make the back button an icon so the header reads at a glance."


def test_only_notes_to_the_agent_give_no_goal():
    body = ("Work in your worktree with your own subagent workflow. Commit as you go. Do not push.\n\n"
            "## Review round 2\n\nSame file scope.\n\nRead and follow `CARD.md` in full.\n\n"
            "Never run pytest, linters or builds on this host.")
    t = task_text(body)
    assert t["goal"] is None
    assert t["description"]  # the text is still shown


def test_agent_instructions_without_a_heading_are_not_the_goal():
    for line in ("Your earlier run already finished this card: the commits are in this worktree.",
                 "Same file scope.", "Read and follow `CARD.md` in full (it is the spec).",
                 "Do not run `npm ci`, `vitest` or any build.", "Never run pytest on this host.",
                 "On your base `origin/main`: the helper and its tests.", "Then `kanban_request_review` with the list.",
                 "Work every numbered item in the latest comment, then report per item.",
                 "Keep the reviewed head and add one commit.", "Read code only from origin/main.",
                 "Starts after PR #12 is merged.", "Starts only after the parent card is merged.", "Then add `self.hook()` next to the other call.",
                 "Nothing else changes.", "Write and update tests, don't run them; CI runs them.", "placeholder",
                 "In `src/app.ts`:"):
        assert task_text(line + "\n\nThe uploader drops large files.")["goal"] == "The uploader drops large files.", line


def test_a_sentence_that_only_cites_a_ruling_gives_way_to_the_next():
    assert task_text("## Why\n\nThe owner's ruling R2 b (2 Jan 2026). Today the label names the wrong length.")[
        "goal"] == "Today the label names the wrong length."
    assert task_text("Approved on 3 Jan 2026 (D-12). Add a waitlist button to the pricing page.")["goal"] == \
        "Add a waitlist button to the pricing page."
    # A ruling with its content after a colon is the goal.
    assert task_text("## Goal\n\nC18 (owner feedback, 1 Dec 2026, order 01ABC): three checkout fixes.")["goal"] == \
        "C18 (owner feedback, 1 Dec 2026, order 01ABC): three checkout fixes."


def test_a_finished_round_zero_heading_is_a_run_note():
    body = ("## Review round 1: done\n\nFix the test.\n\n## Round 0 (done): original brief below.\n\nKeep it.\n\n"
            "# Price test, part 2\n\nShow the new price to half the visitors.")
    t = task_text(body)
    assert t["goal"] == "Show the new price to half the visitors."
    assert t["description"].startswith("# Price test, part 2\n\nShow the new price")


def test_a_sentence_that_only_places_the_card_gives_way_to_the_next():
    assert task_text("Card 1 of 3 for the lane work (plan \"Lanes\"). This card makes the lane a value.")["goal"] == \
        "This card makes the lane a value."
    assert task_text("Part 2 of 2 of the search work.\n\n## Why\n\nSearch is slow.")["goal"] == "Search is slow."
    assert task_text("Follow-up to PR #12. Retry the upload once.")["goal"] == "Retry the upload once."
    # With what it is after a colon, it is the goal.
    assert task_text("Collection phase 0, card A (plan Task 1): the new tables.")["goal"] == \
        "Collection phase 0, card A (plan Task 1): the new tables."


def test_the_words_after_an_attribution_are_the_goal_unless_quoted():
    body = "## Why\n\nThe owner approved on 14 Nov 2026 (thread 12): move the content plan into the app. It is spread."
    assert task_text(body)["goal"] == "Move the content plan into the app."
    # A quoted complaint after the colon is not the goal (the issue body above keeps its next paragraph).
    assert task_text(FILING_RULE_BODY)["goal"] == "The epic page Next step field is mostly empty or generic."


def test_details_under_a_sub_heading_are_not_the_goal():
    body = "## Why\n\n- a list only\n\n## What\n\nFiles (exactly these):\n\n### src/rules.ts\n\nStarts with a mock of the store."
    assert task_text(body)["goal"] is None


def test_card_without_notes_keeps_its_description_byte_for_byte():
    body = "Intro line.\n\n## Scope\n\nOnly the parser.\n\n## Notes\n\nNone."
    assert task_text(body)["description"] == body


def test_crlf_and_blank_runs():
    t = task_text("First line.\r\n\r\n\r\n\r\nSecond.\r\n")
    assert t["description"] == "First line.\n\nSecond."


def test_an_item_with_only_a_done_means_takes_its_goal_from_it():
    """An Orca item with no description: the done-means is the only text its owner wrote about the outcome, so
    its first usable sentence is the goal as well as the done when."""
    t = task_text(None, "Readout of the live test with a verdict, sent to the owner. Then the fixes.")
    assert t == {"goal": "Readout of the live test with a verdict, sent to the owner.", "description": None,
                 "done_when": "Readout of the live test with a verdict, sent to the owner. Then the fixes."}
    assert task_text("", "Uploads retry")["goal"] == "Uploads retry"
    long = "Both projects ready for a dry triage run: old agents paused, budgets, labels, review check, mapping"
    assert task_text(None, long + "; no runs yet")["goal"] == _cut(long + "; no runs yet")


def _cut(s):
    from loopboard.source_text import _cut_words
    return _cut_words(s, GOAL_MAX)


def test_a_done_means_never_gives_the_goal_when_the_body_has_text():
    """A description that gives no goal keeps none (an empty goal is better than an instruction)."""
    body = "Your earlier run already finished this card: the commits are in this worktree."
    assert task_text(body, "Uploads retry")["goal"] is None


def test_a_done_means_that_is_a_note_to_the_agent_gives_no_goal():
    assert task_text(None, "Do not run the tests; report back.")["goal"] is None


def test_a_link_alone_among_label_lines_is_not_the_goal():
    body = ("Ticket: #40\nhttps://github.com/acme/app/issues/40\nRisk: low, one screen.\n\n## Agent brief\n"
            "**Problem:** the upload times out after 25 s. It then retries.\n**Evidence:** `src/up.ts:12`.")
    assert task_text(body)["goal"] == "the upload times out after 25 s."
    assert task_text("https://example.test/a\nUploads time out. More.")["goal"] == "Uploads time out."


def test_a_problem_label_gives_way_to_an_intro():
    assert task_text("Uploads retry.\n\n**Problem:** they time out.")["goal"] == "Uploads retry."


def test_a_dispatch_line_gives_way_to_the_next_text():
    body = "Dispatched by [OPS-1](/OPS/issues/OPS-1) (triage, 2 Jan 2026).\n\n**Problem:** uploads time out."
    assert task_text(body)["goal"] == "uploads time out."


def test_a_checklist_that_is_not_the_criteria_stays_in_the_description():
    t = task_text("Uploads retry.\n\n- [x] screenshots attached\n", checklist=False)
    assert t["done_when"] is None and "- [x] screenshots attached" in t["description"]
    assert task_text("Fix.\n\nDone when: it works.", checklist=False)["done_when"] == "it works."
