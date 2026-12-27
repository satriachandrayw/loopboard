"""The brief's Last (issue #29): the newest row that says where the work stands, picked from the whole history.

Counts: an agent's line, a nudge and the agent's reply, a question asked or an answer given, an item opened,
merged, closed or released, a status change of the task or of a linked item (by status category), marked stalled
or no longer stalled. Never: every filing, clean-up and sync row (they stay in the activity)."""
import pytest

from loopboard import reads
from tests.test_activity import TASK_PAGE_CALLS, ev, ev_by, gt, mk_line, text_world
from tests.test_reads import NOW
from tests.test_reads_decisions import mk_decision
from tests.screen import as_before

AGENT_LINE = "Post drafted and ready for review."  # text_world's agent line, 20 s old


def last_of(out):
    r = out["last"]
    if r is None:
        return None
    return (r["type"], r.get("kind") or r.get("status"), r.get("text") or r.get("payload") or r.get("reply_code"))


async def detail(repo, **kw):
    return await reads.task_detail(repo, key="DEMO-1", now=NOW, **kw)


# Each case writes one row 5 s old, newer than the agent line.
COUNTS = {
    "agent line": lambda repo, t, i: mk_line(repo, i["orca"], "event:9", NOW - 5, "Tests pass.", by="coder"),
    "nudge": lambda repo, t, i: ev_by(repo, NOW - 5, "owner@example.com", "api", "task", t, "task.message_queued",
                                      {"message": 1, "kind": "comment"}),
    "agent reply": lambda repo, t, i: ev_by(repo, NOW - 5, "runner:orca", "api", "task", t, "task.message_acted",
                                            {"message": 1, "reply": "Done, PR is up."}),
    "question asked": lambda repo, t, i: mk_decision(repo, "D-9", task_id=t, status="open", at=NOW - 5),
    "answer given": lambda repo, t, i: mk_decision(repo, "D-9", task_id=t, status="answered", answer="a",
                                                   at=NOW - 5),
    "question set on the task": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "task", t, "task.updated",
                                                         {"question": gt(None, "Ship it?"),
                                                          "ask_kind": gt(None, "decide")}),
    "pr opened": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.created",
                                       {"source": "github", "external_id": "o/r#5"}),
    "pr closed": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.updated",
                                       {"status_category": gt("review", "canceled"), "raw_status": gt("open", "closed")}),
    "pr merged": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.updated",
                                       {"merged_at": gt(None, NOW - 5), "raw_status": gt("open", "merged")}),
    "pr live": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.updated", {"live_at": gt(None, NOW - 5)}),
    "pr deployed": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.deployed", {"env": "production"}),
    "issue status, old plain shape": lambda repo, t, i: ev(repo, NOW - 5, "item", i["issue"], "item.updated",
                                                          {"status_category": "done", "raw_status": "closed"}),
    "task status": lambda repo, t, i: ev_by(repo, NOW - 5, "owner@example.com", "api", "task", t,
                                            "task.status_changed", {"from": "todo", "to": "in_progress"}),
    "done confirmed": lambda repo, t, i: ev_by(repo, NOW - 5, "owner@example.com", "api", "task", t,
                                               "task.done_confirmed", {}),
    "marked stalled": lambda repo, t, i: ev_by(repo, NOW - 5, "cron", "cron", "task", t, "stall.started",
                                               {"stalled_since": NOW - 5}),
    "no longer stalled": lambda repo, t, i: ev_by(repo, NOW - 5, "cron", "cron", "task", t, "stall.cleared",
                                                  {"stalled_since": None}),
}

NEVER = {
    "labels": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.updated", {"labels": gt([], ["ui"])}),
    "change type": lambda repo, t, i: ev_by(repo, NOW - 5, "work-type", "cron", "task", t, "task.updated",
                                            {"change_type": gt(None, "bug"), "change_type_source": "label",
                                             "change_type_confidence": None}),
    "source text": lambda repo, t, i: ev(repo, NOW - 5, "item", i["issue"], "item.updated", {"text_changed": True}),
    "backfill": lambda repo, t, i: ev_by(repo, NOW - 5, "backfill-script", "backfill", "task", t, "task.updated",
                                         {"goal": "Ship the post.", "source": "DEMO-1"}),
    "task waiter flip": lambda repo, t, i: ev(repo, NOW - 5, "task", t, "task.updated",
                                              {"waiting_on": gt("agent:a", "human:owner")}),
    "issue waiter flip": lambda repo, t, i: ev(repo, NOW - 5, "item", i["issue"], "item.updated",
                                               {"waiting_on": gt("agent:a", "human:owner")}),
    "owner": lambda repo, t, i: ev_by(repo, NOW - 5, "owner@example.com", "api", "task", t, "task.updated",
                                      {"owner": gt("a", "b")}),
    "title": lambda repo, t, i: ev(repo, NOW - 5, "item", i["issue"], "item.updated", {"title": gt("a", "b")}),
    "epic move": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "task", t, "task.updated",
                                          {"epic_key": gt(None, "DEMO-E1")}),
    "item linked": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "item", i["pr"], "item.linked",
                                            {"task_key": "DEMO-1"}),
    "item filed": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.filed", {"filing": "epic"}),
    "task merged in": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "task", t, "task.updated",
                                               {"merged_from": "DEMO-2", "refs": gt([], ["DEMO-2"])}),
    "task moved": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "task", t, "task.moved",
                                           {"from": "DEMO-1", "to": "LAW-1"}),
    "doc links": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "task", t, "doc_links.replaced",
                                          {"added": ["plan"], "removed": []}),
    "task edit": lambda repo, t, i: ev_by(repo, NOW - 5, "owner@example.com", "api", "task", t, "task.updated",
                                          {"description": gt("a", "b"), "priority": gt("low", "high")}),
    "decision moot": lambda repo, t, i: mk_decision(repo, "D-9", task_id=t, status="moot", at=NOW - 5),
    "runner next step alone": lambda repo, t, i: ev(repo, NOW - 5, "item", i["orca"], "item.updated",
                                                    {"next_step": gt(None, "Draft the post"),
                                                     "blocked_reason": gt(None, "x")}),
    "message delivered": lambda repo, t, i: ev_by(repo, NOW - 5, "runner:orca", "api", "task", t,
                                                  "task.message_delivered", {"message": 1}),
    "runner status the page folds": lambda repo, t, i: ev(repo, NOW - 5, "item", i["card"], "item.updated",
                                                          {"status_category": gt("in_progress", "review"),
                                                           "raw_status": gt("running", "review")}),
    "source status only": lambda repo, t, i: ev(repo, NOW - 5, "item", i["pr"], "item.updated",
                                                {"raw_status": gt("open", "draft")}),
    "task created": lambda repo, t, i: ev_by(repo, NOW - 5, "agent-a", "api", "task", t, "task.created",
                                             {"key": "DEMO-1"}),
    "activity time bump": lambda repo, t, i: ev(repo, NOW - 5, "item", i["issue"], "item.updated",
                                                {"last_activity_at": gt(NOW - 60, NOW - 5)}),
}


@pytest.mark.parametrize("case", sorted(COUNTS))
async def test_a_row_that_says_where_the_work_stands_is_last(repo, case):
    t, i = await text_world(repo)
    await COUNTS[case](repo, t, i)
    out = await detail(repo)
    assert out["last"] is not None and out["last"]["at"] == NOW - 5, case


@pytest.mark.parametrize("case", sorted(NEVER))
async def test_a_filing_or_clean_up_row_is_never_last(repo, case):
    t, i = await text_world(repo)
    await NEVER[case](repo, t, i)
    out = await detail(repo)
    assert last_of(out) == ("progress", "result", AGENT_LINE), case


async def test_last_reaches_past_the_first_page_at_no_d1_cost():
    """Twelve newer rows that never count fill the first page; Last is still the agent line, in both modes, and the
    read costs what it did."""
    from tests.test_reads_cost import counting_repo

    async def calls(noise):
        db, repo = await counting_repo()
        t, i = await text_world(repo)
        for n in range(noise):
            await ev(repo, NOW - 10 + n % 5, "item", i["issue"], "item.updated", {"labels": gt([], [f"l{n}"])})
        db.log.clear()
        d = await detail(repo)
        a = await detail(repo, changes="all")
        assert last_of(d) == last_of(a) == ("progress", "result", AGENT_LINE)
        assert noise == 0 or all(r["type"] != "progress" for r in d["activity"])
        return len(db.log)

    assert await calls(12) == await calls(0) == 2 * TASK_PAGE_CALLS


async def test_last_carries_its_item_like_an_activity_row(repo):
    t, i = await text_world(repo)
    await ev(repo, NOW - 5, "item", i["pr"], "item.created", {"source": "github", "external_id": "o/r#5"})
    out = await detail(repo)
    assert as_before(out["last"]["item"]) == {"source": "github", "title": "feat: post", "url": None, "external_id": "o/r#5"}


async def test_a_task_with_no_row_that_counts_has_no_last(repo):
    from tests.test_reads import mk_epic, mk_task

    t = await mk_task(repo, epic_id=await mk_epic(repo))
    await ev_by(repo, NOW - 50, "agent-a", "api", "task", t, "task.created", {"key": "DEMO-1"})
    await ev_by(repo, NOW - 40, "agent-a", "api", "task", t, "task.updated", {"epic_key": gt(None, "DEMO-E1")})
    out = await detail(repo)
    assert out["last"] is None and out["activity_total"] == 2


async def test_activity_time_bumps_fold_with_the_sync_changes(repo):
    """Both shapes: the {from, to} one and the older plain value."""
    t, i = await text_world(repo)
    await ev(repo, NOW - 9, "item", i["issue"], "item.updated", {"last_activity_at": gt(NOW - 60, NOW - 9)})
    await ev(repo, NOW - 8, "item", i["pr"], "item.updated", {"last_activity_at": NOW - 8})
    out = await detail(repo, activity_limit=50)
    assert out["sync_hidden"] == 2 and out["activity_total"] == 1
