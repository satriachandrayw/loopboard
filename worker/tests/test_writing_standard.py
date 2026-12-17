"""The writing standard for epic and task text (docs/design-writing-standard.md): a goal is one short
sentence, a description 2 to 5 short plain sentences (a `Details:` block may follow), done when 1 to 5 short
outcomes, and one check at the end (a `Check:` last line of done when). Each check returns what breaks the
standard; [] when the text meets it."""
import pytest

from loopboard import writing_standard as ws

GOAL = "Owners see which exports failed without opening the logs."
DESCRIPTION = ("Exports fail silently when the storage quota is full. Owners only find out when a customer "
               "complains. This adds a failed-export list to the dashboard.")
DONE = ("- A failed export shows on the dashboard within 5 minutes.\n- Each row links to the export's log.\n"
        "Check: fail one export on staging and open the dashboard.")


def test_text_in_the_standard_passes():
    assert ws.goal_problems(GOAL) == []
    assert ws.description_problems(DESCRIPTION) == []
    assert ws.done_problems(DONE) == [] and not ws.check_missing(DONE)


@pytest.mark.parametrize("goal,problem", [
    ("Ship it. Then tell the owner.", "more than one sentence"),
    ("Owners see " + "every single failed export of the last week " * 3 + "now.", "over 20 words"),
    ("Owners see which exports failed without opening the logs and what…", "cut off"),
    ("Your earlier run already finished this card, so only report.", "a note to the agent"),
    ("- Owners see failed exports.", "a list or heading"),
    ("## Goal", "a list or heading"),
])
def test_goal_problems(goal, problem):
    assert problem in ws.goal_problems(goal)


def test_blank_goal_is_not_a_style_problem():
    # a missing goal is its own rule (`goal`), not a style problem
    assert ws.goal_problems(None) == [] and ws.goal_problems("  ") == []


@pytest.mark.parametrize("description,problem", [
    ("Exports fail silently.", "fewer than 2 sentences"),
    (" ".join(["Exports fail silently."] * 6), "more than 5 sentences"),
    ("Exports fail " + "when the storage quota of the account that owns the bucket is full " * 3 + ".",
     "a sentence over 25 words"),
    ("## Review round 2\nFixed the tests. Ran the gate.", "headings, lists or code"),
    ("Exports fail silently. Fix it:\n- add a list\n- add a log", "headings, lists or code"),
    ("Exports fail silently. Run this:\n```\nnpm test\n```", "headings, lists or code"),
    ("Exports fail silently. Owners only find out when a customer complains and…", "cut off"),
])
def test_description_problems(description, problem):
    assert problem in ws.description_problems(description)


def test_description_reads_only_the_prose_before_details():
    text = DESCRIPTION + "\n\nDetails:\n- `web/src/Exports.tsx`\n- PR #12\n- ```npm test```"
    assert ws.description_problems(text) == []
    assert ws.split_details(text) == (DESCRIPTION, "- `web/src/Exports.tsx`\n- PR #12\n- ```npm test```")
    assert ws.split_details(DESCRIPTION) == (DESCRIPTION, "")


def test_urls_and_abbreviations_do_not_split_sentences():
    text = ("See https://example.com/a.b?c=1 for the export log. It runs e.g. every hour on v1.2 of the app.")
    assert ws.sentences(text) == ["See https://example.com/a.b?c=1 for the export log.",
                                  "It runs e.g. every hour on v1.2 of the app."]


def test_blank_and_auto_descriptions_are_other_rules():
    assert ws.description_problems(None) == []
    assert ws.description_problems("Created from https://github.com/acme/app/pull/1") == []


@pytest.mark.parametrize("done,problem", [
    ("It is live.", "not a list"),
    ("\n".join(f"- Outcome {n}." for n in range(6)), "more than 5 outcomes"),
    ("Done when:\n- One.\n- Two.", "not a list"),
    ("- One.\n- " + "the export page shows every failed export with its owner and its size " * 3, "an outcome over 25 words"),
    ("- One.\nCheck: " + "open the export page and look at every failed export with its owner and size " * 3,
     "the check is over 25 words"),
    ("Check: run the export tests.", "no outcomes"),
])
def test_done_problems(done, problem):
    assert problem in ws.done_problems(done)


def test_numbered_and_star_bullets_count_and_one_outcome_is_enough():
    assert ws.done_problems("1. One.\n2) Two.\n* Three.") == []
    assert ws.done_problems("- The export page lists failed exports.") == []


def test_auto_and_blank_done_when_are_other_rules():
    assert ws.done_problems("The linked work is live.") == [] and not ws.check_missing("The linked work is live.")
    assert ws.done_problems("") == [] and not ws.check_missing(None)


def test_the_check_is_the_labelled_last_line():
    assert ws.split_check(DONE) == ("- A failed export shows on the dashboard within 5 minutes.\n- Each row links to "
                                    "the export's log.", "fail one export on staging and open the dashboard.")
    assert ws.split_check("- One.\n- One check at the end: run `npm test`.") == ("- One.", "run `npm test`.")
    assert ws.split_check("- One.\n**Check:** read the row back.") == ("- One.", "read the row back.")
    # a Check line that is not the last line is an outcome, and no label means no check
    assert ws.split_check("Check: one.\n- Two.") == ("Check: one.\n- Two.", None)
    assert ws.split_check("- One.") == ("- One.", None) and ws.split_check(None) == ("", None)


def test_real_done_when_without_a_check_misses_it():
    assert ws.check_missing("- A failed export shows on the dashboard.")
    assert not ws.check_missing(DONE)


def test_epic_text_checks_only_its_first_paragraph_as_the_goal():
    # an epic has one text field: its first paragraph is the goal, the rest is read under the layout pick
    assert ws.epic_goal(GOAL + "\n\n" + DESCRIPTION) == GOAL
    assert ws.goal_problems(ws.epic_goal(GOAL + "\n\n" + DESCRIPTION)) == []
    assert "more than one sentence" in ws.goal_problems(ws.epic_goal(DESCRIPTION))


def test_an_epic_goal_is_capped_at_the_characters_that_fit_a_board_card():
    """Measured on the board card (218 px goal box at 1024 to 1440, 348 px on a phone): every real goal cut to
    96 characters fits its 3 lines and the first breaks at 97, so an epic goal is flagged over 95."""
    assert ws.EPIC_GOAL_CHARS == 95
    fits = "Shoppers see their delivery date on the cart page before they pay, so fewer orders get cancelled."[:95]
    assert len(fits) == 95 and ws.goal_problems(fits, max_chars=ws.EPIC_GOAL_CHARS) == []
    long = "Shoppers see their delivery date on the cart page before they pay, so far fewer orders get cancelled."
    assert len(long) > 95
    assert ws.goal_problems(long, max_chars=ws.EPIC_GOAL_CHARS) == ["over 95 characters"]
    assert ws.goal_problems(long) == []  # a task goal keeps its own 100-character field limit
