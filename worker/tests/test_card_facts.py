"""The facts of a board card and a Needs you row (docs/design-task-page-f.md): PRs by state, the last change, the
agent's next step, and the card a Needs you row belongs to."""
import re
from pathlib import Path

from loopboard import reads
from loopboard.card_facts import PR_TONES, card_facts, last_change, next_hint, pr_counts
from tests.test_reads import NOW, H, mk_epic, mk_item, mk_task
from tests.test_reads_decisions import mk_decision
from tests.screen import as_before

_ID = iter(range(1, 10_000))


def link(source="github", cat="review", ext="owner/app#1", **kw):
    return {"id": next(_ID), "source": source, "external_id": ext, "status_category": cat, "filing": "epic",
            "waiting_on": None, "merged_at": None, "live_at": None, "next_step": None, "last_activity_at": NOW, **kw}


def test_pr_counts_by_state():
    items = [link(merged_at=1, live_at=2), link(merged_at=1, live_at=2, cat="done"), link(merged_at=1),
             link(waiting_on="human:owner"), link(waiting_on="source:CI"), link(waiting_on="agent:bot"),
             link(cat="in_progress", waiting_on="agent:bot"), link(),
             # none of these is a pull request of the task's work
             link(cat="canceled"), link(filing="ignored"), link("orca", "in_progress"), link("github-issues", "todo")]
    assert pr_counts(items) == {"live": 2, "merged": 1, "you": 1, "checks": 1, "agent": 1, "draft": 2}


def test_no_pull_request_gives_no_counts():
    assert pr_counts([link("github-issues", "todo"), link(cat="canceled")]) is None
    assert card_facts([]) == {}


def test_last_change_newest_link():
    items = [link(ext="owner/app#7", merged_at=NOW - H, last_activity_at=NOW - H),
             link("orca", "in_progress", last_activity_at=NOW - 2 * H),
             link(ext="owner/app#9", cat="canceled", last_activity_at=NOW)]
    assert last_change(items) == {"at": NOW - H, "text": "PR #7 merged"}
    assert last_change([]) is None


def test_last_change_never_contradicts_the_marker_or_says_ask_item():
    """An idle agent's card is still in progress at the source: Last must not say it runs beside Not working."""
    said = {(s, c): last_change([link(s, c, ext="x#1")])["text"] for s, c in
            [("kanban", "in_progress"), ("orca", "in_progress"), ("kanban", "review"), ("hermes-asks", "todo"), ("asks", "done")]}
    assert list(said.values()) == ["Kanban card updated", "Orca item updated", "Kanban card in review", "question asked",
                                   "question closed"]


def test_next_hint_from_running_agent_link():
    items = [link("orca", "in_progress", next_step="Older step", last_activity_at=NOW - H),
             link("kanban", "in_progress", next_step=" Write the tests ", last_activity_at=NOW - 60),
             link("orca", "done", next_step="Finished step"), link("github", "review", next_step="Not an agent")]
    assert next_hint(items) == "Write the tests"
    assert next_hint(items[2:]) is None


def test_pr_counts_match_web_tags():
    """The web colours the task page's bar by prTag and the card's by these counts: same states, same order."""
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "brief.ts").read_text()
    order = re.search(r"export const PR_TONES: PrTone\[\] = \[([^\]]+)\]", ts)
    assert order and tuple(re.findall(r"'(\w+)'", order.group(1))) == PR_TONES
    body = ts[ts.index("export function prTag("):]
    body = body[:body.index("\n}\n")]
    assert re.findall(r"tone: '(\w+)'", body) == ["live", "merged", "draft", "draft", "draft", "you", "checks", "agent", "draft"]


async def test_board_task_view_carries_the_facts(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, status="in_progress")
    await mk_item(repo, "owner/app#3", e, "review", source="github", merged=NOW - H, live=NOW - H, task_id=t, last=NOW - H)
    await mk_item(repo, "owner/app#4", e, "review", source="github", waiting_on="human:owner", task_id=t, last=NOW - 60)
    await mk_task(repo, epic_id=e, summary="plain")
    out = await reads.tasks_board(repo, project_key="DEMO", now=NOW)
    views = {v["key"]: v for lane in out["lanes"] for ts in lane["tasks"].values() for v in ts}
    assert views["DEMO-1"]["pr_counts"] == {"live": 1, "merged": 0, "you": 1, "checks": 0, "agent": 0, "draft": 0}
    assert views["DEMO-1"]["last_change"] == {"at": NOW - 60, "text": "PR #4 open"}
    assert not {"pr_counts", "last_change", "next_hint"} & set(views["DEMO-2"])


async def _ask(repo, t, code):
    await repo.execute("update tasks set question = 'Go?', answer_how = 'Reply:', reply_code = ? where id = ?", (code, t))


async def test_needs_you_task_row_carries_its_card(repo):
    e = await mk_epic(repo)
    t = await mk_task(repo, epic_id=e, summary="Card form", waiting_on="human:owner")
    await _ask(repo, t, "D-1")
    await mk_item(repo, "owner/app#5", e, "review", source="github", waiting_on="human:owner", task_id=t)
    (row,) = await reads.needs_you(repo, now=NOW)
    assert (row["card"]["key"], row["card"]["title"]) == ("DEMO-1", "Card form")
    assert row["card"]["pr_counts"]["you"] == 1
    assert as_before(row["card"]["links_summary"]) == {"github": {"count": 1, "state": "open"}}


async def test_needs_you_row_names_the_card_its_decision_is_about(repo):
    """An ask's own task has no pull request; the row shows the card the decision is linked to, with no D1 call more."""
    e = await mk_epic(repo)
    work = await mk_task(repo, epic_id=e, summary="Card form")
    await mk_item(repo, "owner/app#6", e, "review", source="github", merged=NOW, live=NOW, task_id=work)
    await mk_item(repo, "t_1", e, "in_progress", task_id=work)
    ask = await mk_task(repo, epic_id=e, summary="Go?", waiting_on="human:owner")
    await _ask(repo, ask, "D-2")
    await mk_decision(repo, "D-2", task_id=work)
    page = await reads.needs_you_page(repo, now=NOW, limit=10)
    row = next(r for r in page["rows"] if r["ref"] == "DEMO-2")
    assert (row["card"]["key"], row["card"]["title"], row["card"]["pr_counts"]["live"]) == ("DEMO-1", "Card form", 1)


async def test_only_task_rows_carry_a_card(repo):
    e = await mk_epic(repo, waiting_on="human:owner")
    await repo.execute("update epics set question = 'Start?', answer_how = 'Reply:', reply_code = 'e go' where id = ?", (e,))
    await mk_item(repo, "owner/app#8", e, "review", source="github", merged=NOW)
    rows = await reads.needs_you(repo, now=NOW)
    assert {r["kind"] for r in rows} == {"epic", "release"}
    assert not any("card" in r for r in rows)
