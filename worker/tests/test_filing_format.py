"""The filing format check (docs/design-filing-format.md): what a task, an epic and a pull request miss.
Flags only: nothing is refused."""
import pytest

from loopboard import filing_format as ff
from loopboard.model import AUTO_DONE_WHEN
from loopboard import writing_standard as ws

# Text in the writing standard (docs/design-writing-standard.md).
GOAL = "Owners see which exports failed."
DESCRIPTION = "Exports fail silently today. This lists the failed ones on the dashboard."
CRITERIA = "- A failed export shows on the dashboard.\n- Each row links to its log.\nCheck: fail one export and open the dashboard."


def task(**kw):
    base = {"id": 1, "key": "DEMO-1", "epic_id": 3, "summary": "Ship it", "goal": GOAL, "description": DESCRIPTION,
            "done_when": CRITERIA, "owner": "agent:coder", "change_type": "bug", "change_type_source": "label",
            "change_type_confidence": None, "likely_duplicate_of": None, "reply_code": None,
            "created_at": ws.STANDARD_SINCE}
    return {**base, **kw}


def test_complete_task_has_no_gaps():
    assert ff.task_gaps(task()) == []


def test_task_gaps_in_template_order():
    t = task(epic_id=None, description="Created from https://github.com/acme/app/pull/1", done_when=AUTO_DONE_WHEN,
             owner="github", change_type=None, change_type_source=None, goal=None)
    assert ff.task_gaps(t) == ["epic", "goal", "summary", "done_when", "owner", "type"]
    assert ff.task_gaps(task(owner="human:owner")) == []
    assert ff.task_gaps(task(owner="  ")) == ["owner"]
    assert ff.task_gaps(task(description="Migrated from kanban:t_1")) == ["summary"]


def test_ai_type_below_the_cut_is_unsure():
    # the cut is 0.5 (D-6165): below it the AI type is unsure, at or above it the type stands
    assert ff.task_gaps(task(change_type_source="ai", change_type_confidence=0.49)) == ["type_unsure"]
    assert ff.task_gaps(task(change_type_source="ai", change_type_confidence=0.5)) == []
    assert ff.task_gaps(task(change_type_source="ai", change_type_confidence=0.62)) == []


def test_web_and_worker_share_the_cut():
    """web/src/filingFormat.ts DECISIVE mirrors worktype.DECISIVE; the two must not drift."""
    import re
    from pathlib import Path
    from loopboard.worktype import DECISIVE
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "filingFormat.ts").read_text()
    assert DECISIVE == 0.5
    assert float(re.search(r"export const DECISIVE = ([0-9.]+)", ts).group(1)) == DECISIVE


def test_duplicate_gap_and_label():
    t = task(likely_duplicate_of=7)
    assert ff.task_gaps(t) == ["duplicate"]
    assert ff.label("duplicate", {"likely_duplicate_key": "DEMO-7"}) == (
        "Likely duplicate of DEMO-7: link recurring upkeep to its standing task")
    assert ff.label("type_unsure", {"change_type": "chore", "change_type_confidence": 0.42}) == (
        "Type unsure: AI says chore (42%)")


def test_decision_tasks_and_older_rows_are_never_checked():
    assert ff.task_gaps(task(reply_code="D-1", epic_id=None)) == []
    assert ff.task_gaps(task(epic_id=None), since=ws.STANDARD_SINCE + 1) == []
    assert ff.task_gaps(task(epic_id=None), since=ws.STANDARD_SINCE) == ["epic"]


def epic(**kw):
    base = {"id": 3, "goal": GOAL, "change_type": "enhancement", "change_type_source": "manual",
            "change_type_confidence": None, "created_at": 100}
    return {**base, **kw}


DOCS = [{"role": "design", "ref": "designs/X.md"}, {"role": "plan", "ref": "plans/X.md"}]


def test_epic_gaps():
    assert ff.epic_gaps(epic(), DOCS) == []
    assert ff.epic_gaps(epic(goal=" ", change_type=None, change_type_source=None), []) == [
        "goal", "design_or_plan", "type"]
    assert ff.epic_gaps(epic(), DOCS[:1]) == [] == ff.epic_gaps(epic(), DOCS[1:])  # one of the two is enough
    assert ff.epic_gaps(epic(), []) == ["design_or_plan"] and ff.epic_gaps(epic(collection=1), []) == []
    assert ff.epic_gaps(epic(), [], since=101) == []


@pytest.mark.parametrize("item,gaps", [
    ({"title": "fix: x", "named_key": "DEMO-1", "closes": None}, []),
    ({"title": "fix: x (DEMO-12)", "named_key": None, "closes": None}, []),
    ({"title": "fix(DEMO-E2): x", "named_key": None, "closes": None}, []),
    ({"title": "fix: x", "named_key": None, "closes": "[12]"}, []),
    ({"title": "fix: x", "named_key": None, "closes": "[]"}, ["key"]),
    ({"title": "Bump vite from 7.1 to 7.2", "named_key": None, "closes": None}, ["key"]),
])
def test_pr_gaps(item, gaps):
    assert ff.pr_gaps({"source": "github", "created_at": 100, **item}) == gaps


def test_only_pull_requests_get_the_pr_check():
    assert ff.pr_gaps({"source": "kanban", "title": "x", "named_key": None, "closes": None, "created_at": 1}) == []


@pytest.mark.parametrize("summary,norm", [
    ("docs(paperclip): sync backlog triage routine with live rev 13", "sync backlog triage routine with live"),
    ("docs(PASA-9155): lifecycle routine rev 12 — close the 4 week-2 gaps", "lifecycle routine close the gaps"),
    ("Bump vite from 7.1.2 to 7.1.5 in /web", "bump vite from to in web"),
    ("chore(deps): bump fastapi to 0.120.1", "bump fastapi to"),
])
def test_normalize(summary, norm):
    assert ff.normalize(summary) == norm


@pytest.mark.parametrize("summary,yes", [
    ("docs(paperclip): sync backlog triage routine with live rev 13", True),
    ("Lifecycle routine revision 4", True), ("Bump vite from 7.1.2 to 7.1.5", True),
    ("Weekly report 2026-12-07", True), ("Release v1.4.2", True),
    ("Add the checkout page", False), ("Fix the 2 failing tests", False),
])
def test_per_revision(summary, yes):
    assert ff.per_revision(summary) is yes


def t(tid, summary, project=1, **kw):
    return {"id": tid, "project_id": project, "summary": summary, "reply_code": None, "merged_into": None, **kw}


def test_find_duplicates_points_new_revisions_at_the_oldest_task():
    rows = [t(1, "docs(paperclip): sync backlog triage routine with live rev 13"),
            t(2, "docs(paperclip): sync Replay Vision Triage routine with live rev 11"),
            t(3, "docs: sync backlog triage routine with live rev 16"),
            t(4, "docs: sync backlog triage routine with live rev 17"),
            t(5, "sync backlog triage routine with live rev 18", project=2),
            t(6, "Add the checkout page"), t(7, "Add the checkout page"),
            t(8, "Merge #3826 (Replay Vision rev 9)?", reply_code="D-9"),
            t(9, "Merge #3827 (Replay Vision rev 10)?", reply_code="D-10")]
    assert ff.find_duplicates(rows, open_ids={3, 4, 5, 7, 9}) == {3: 1, 4: 1}


def test_find_duplicates_matches_a_reworded_revision_of_the_same_routine():
    rows = [t(1, "docs(paperclip): sync backlog triage routine with live rev 13"),
            t(2, "docs(paperclip): sync CTO - GitHub Backlog Triage to live rev 16 (build slots 10/10)"),
            t(3, "docs(paperclip): sync Replay Vision Triage routine with live rev 11"),
            t(4, "docs(paperclip): sync Replay Vision Triage rev 12 and Weekly Funnel Watch rev 6"),
            t(5, "docs(paperclip): Replay Vision researches the last run's carry-overs (rev 13)"),
            t(6, "Bump react from 19.1 to 19.2 in /web"), t(7, "Bump vite from 7.1 to 7.2 in /web")]
    assert ff.find_duplicates(rows, open_ids={2, 4, 5, 6, 7}) == {2: 1, 4: 3}


def test_find_duplicates_skips_design_tasks_and_other_dependency_groups():
    rows = [t(1, "docs: GitHub backlog pipeline (agent-run triage to PR) + routine sources"),
            t(2, "docs(paperclip): sync backlog triage routine with live rev 13"),
            t(3, "chore(deps): bump the security-runtime group across 1 directory with 2 updates"),
            t(4, "chore(dev-deps): bump the security-dev-tools group across 1 directory with 8 updates"),
            t(5, "chore(deps): bump the security-runtime group across 1 directory with 3 updates")]
    assert ff.find_duplicates(rows, open_ids={2, 4, 5}) == {5: 3}


def test_find_duplicates_skips_merged_away_tasks_as_standing():
    rows = [t(1, "Bump vite from 7.1 to 7.2", merged_into=2), t(2, "Bump vite from 7.2 to 7.3"),
            t(3, "Bump vite from 7.3 to 7.4")]
    assert ff.find_duplicates(rows, open_ids={2, 3}) == {3: 2}


def test_epic_spec_and_plan_urls_count_as_design_and_plan():
    e = {"goal": "Pay in one step.", "change_type": "enhancement", "change_type_source": "manual",
         "spec_url": "https://example.com/design", "plan_url": "https://example.com/plan"}
    assert ff.epic_gaps(e, []) == []
    assert ff.epic_gaps({**e, "plan_url": "  "}, []) == []
    assert ff.epic_gaps({**e, "spec_url": None, "plan_url": "  "}, []) == ["design_or_plan"]
    assert ff.epic_gaps({**e, "spec_url": None}, [{"role": "design"}]) == []


# --- the writing standard (docs/design-writing-standard.md): flagged, never refused ---

def test_task_text_that_breaks_the_writing_standard_is_flagged():
    t = task(goal="Ship it. Then tell the owner.", description="## Review round 2\nFixed the tests.",
             done_when="It is live.")
    assert ff.task_gaps(t) == ["goal_plain", "description_plain", "done_plain", "check"]
    assert ff.task_gaps(task(goal=None)) == ["goal"]
    assert ff.task_gaps(task(done_when="- A failed export shows on the dashboard.")) == ["check"]


def test_style_rules_skip_blank_and_auto_text():
    # those parts already have their own rule (goal, summary, done_when); no second flag for them
    t = task(goal=" ", description="Created from kanban:t_1", done_when=AUTO_DONE_WHEN)
    assert ff.task_gaps(t) == ["goal", "summary", "done_when"]


def test_details_after_the_description_are_not_read():
    t = task(description=DESCRIPTION + "\n\nDetails:\n- `web/src/Exports.tsx`\n- ```npm test```")
    assert ff.task_gaps(t) == []


def test_epic_goal_is_one_short_sentence():
    assert ff.epic_gaps(epic(goal=GOAL + "\n\n" + DESCRIPTION), DOCS) == []
    assert ff.epic_gaps(epic(goal=DESCRIPTION), DOCS) == ["goal_plain"]


def test_a_long_epic_goal_is_flagged_only_on_epics_filed_since_the_standard_started():
    long = "Shoppers see their delivery date on the cart page before they pay, so far fewer orders get cancelled."
    assert ff.epic_gaps(epic(goal=long + "\n\n" + DESCRIPTION, created_at=ws.STANDARD_SINCE), DOCS) == ["goal_plain"]
    assert ff.epic_gaps(epic(goal=long + "\n\n" + DESCRIPTION, created_at=ws.STANDARD_SINCE - 1), DOCS) == []
    # a task goal is held by its 100-character field limit, not by this flag
    assert "goal_plain" not in ff.task_gaps(task(goal=long[:100]))


def test_style_labels_say_what_the_standard_wants():
    assert ff.label("goal_plain") == "Goal is not one short sentence"
    assert ff.label("description_plain") == "Description is not 2-5 short plain sentences"
    assert ff.label("done_plain") == "Done when is not 1-5 short outcomes"
    assert ff.label("check") == "No one check at the end"
    assert ff.label("goal") == "No goal"


def test_web_labels_mirror_the_worker_labels():
    """web/src/filingFormat.ts FORMAT_LABELS says what filing_format.LABELS says, rule by rule."""
    import re
    from pathlib import Path
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "filingFormat.ts").read_text()
    block = ts.split("export const FORMAT_LABELS", 1)[1].split("}", 1)[0]
    web = dict(re.findall(r"^\s*(\w+): '([^']*)',", block, re.M))
    assert web == ff.LABELS


def test_a_missing_check_is_flagged_only_on_cards_filed_since_the_standard_started():
    # the owner's call: older cards keep their done when as written; only new filings need the check line
    no_check = "- A failed export shows on the dashboard."
    assert ff.task_gaps(task(done_when=no_check)) == ["check"]
    assert ff.task_gaps(task(done_when=no_check, created_at=ws.STANDARD_SINCE - 1)) == []
    old_style = task(goal="Ship it. Then tell the owner.", done_when="It is live.", created_at=ws.STANDARD_SINCE - 1)
    assert ff.task_gaps(old_style) == ["goal_plain", "done_plain"]  # the other style rules still apply


def test_the_standard_starts_on_16_dec_2026_wib():
    import datetime
    assert datetime.datetime.fromtimestamp(ws.STANDARD_SINCE, datetime.timezone(datetime.timedelta(hours=7))) == (
        datetime.datetime(2026, 12, 16, tzinfo=datetime.timezone(datetime.timedelta(hours=7))))
