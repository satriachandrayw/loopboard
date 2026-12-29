"""The evidence rules per task stage (docs/design-lifecycle-evidence.md), pure functions."""
from loopboard import evidence
from loopboard.derive import derive_task


def task(**over):
    t = {"id": 1, "key": "DEMO-1", "type": "task", "owner": "agent:builder", "reply_code": None, "created_at": 100,
         "epic_id": None, "work_kind": None, "status": "todo", "waiting_on": "agent:builder",
         "origin_item_id": None, "done_confirmed_at": None}
    t.update(over)
    return t


def item(source, cat="in_progress", filing="epic", external_id="1", merged_at=None, live_at=None):
    return {"source": source, "status_category": cat, "filing": filing, "external_id": external_id,
            "merged_at": merged_at, "live_at": live_at, "blocked_reason": None}


def doc(role, ref=None):
    return {"role": role, "ref": ref or f"notes/{role}.md", "kind": "note", "title": role}


DESIGN_PLAN = [doc("design"), doc("plan")]
TRACKER = item("github-issues", "todo", external_id="acme/app#12")
AWAITING = {"status": "done"}  # no links, not confirmed: review, awaiting confirmation


def ev(t, items=(), *, parked=False, docs=(), epic_docs=(), has_repo=True, since=None):
    items = list(items)
    return evidence.task_evidence(t, items, derive_task(t, items), parked=parked, docs=list(docs),
                                  epic_docs=list(epic_docs), has_repo=has_repo, since=since)


def missing(*a, **kw):
    return ev(*a, **kw).missing


def rules(e):
    return [c["rule"] for c in e.checks]


def test_stage_of():
    def stage(t, items=(), parked=False):
        return evidence.stage_of(derive_task(t, list(items)), parked)

    assert stage(task(), parked=True) == "backlog"
    assert stage(task()) == "ready"
    assert stage(task(status="in_progress")) == "in_progress"
    assert stage(task(), [item("kanban", "review")]) == "review"
    assert stage(task(**AWAITING)) == "review"
    assert stage(task(), [item("github", "review", merged_at=5)]) == "review"
    assert stage(task(status="done", done_confirmed_at=5)) is None
    assert stage(task(status="canceled")) is None
    assert stage(task(status="canceled"), parked=True) is None


def test_backlog_needs_tracker():
    assert missing(task(), parked=True) == ["tracker"]
    assert missing(task(), [TRACKER], parked=True) == []
    e = ev(task(), [TRACKER], parked=True)
    assert e.stage == "backlog"
    assert e.checks == [{"rule": "tracker", "ok": True, "ref": "github-issues:acme/app#12"}]


def test_ready_needs_a_design_or_a_plan():
    assert missing(task(), [TRACKER]) == ["design_or_plan"]
    assert missing(task(), [TRACKER], docs=[doc("design")]) == [] == missing(task(), [TRACKER], docs=[doc("plan")])
    e = ev(task(), [TRACKER], docs=DESIGN_PLAN)
    assert e.missing == []
    assert e.checks[1:] == [{"rule": "design_or_plan", "ok": True, "ref": "notes/design.md", "from": "task"}]


def test_epic_docs_count_for_its_tasks():
    e = ev(task(epic_id=7), [TRACKER], docs=[], epic_docs=DESIGN_PLAN)
    assert e.missing == []
    assert e.checks[1] == {"rule": "design_or_plan", "ok": True, "ref": "notes/design.md", "from": "epic"}
    # the task's own link wins over the epic's
    e = ev(task(epic_id=7), [TRACKER], docs=[doc("design", "own.md")], epic_docs=DESIGN_PLAN)
    assert e.checks[1] == {"rule": "design_or_plan", "ok": True, "ref": "own.md", "from": "task"}


def test_a_bug_needs_the_same():
    assert missing(task(type="bug"), [TRACKER], docs=[doc("design")]) == []
    assert rules(ev(task(type="bug"), [TRACKER])) == ["tracker", "design_or_plan"]


def test_a_task_that_fits_no_epic_needs_no_design_or_plan():
    e = ev(task(no_epic=1), [TRACKER])
    assert (e.missing, e.exempt) == ([], [{"rule": "design_or_plan", "why": "no_epic"}])
    for no_epic in (None, 0):  # nobody said so: it is still asked
        assert missing(task(no_epic=no_epic), [TRACKER]) == ["design_or_plan"]
    assert missing(task(no_epic=1, epic_id=7), [TRACKER]) == ["design_or_plan"]  # it has one after all
    # a note it does have still shows
    assert ev(task(no_epic=1), [TRACKER], docs=[doc("plan")]).checks[1]["ref"] == "notes/plan.md"


def test_a_task_of_a_collection_needs_no_design_or_plan():
    e = ev(task(epic_id=7, epic_collection=1), [TRACKER])
    assert (e.missing, e.exempt) == ([], [{"rule": "design_or_plan", "why": "collection"}])
    assert missing(task(epic_id=7, epic_collection=None), [TRACKER]) == ["design_or_plan"]


def test_a_blocked_tracker_issue_needs_no_agent():
    gh, blocked = item("github", "in_progress"), item("github-issues", "blocked")
    e = ev(task(), [blocked, gh], docs=DESIGN_PLAN)
    assert e.stage == "in_progress" and e.missing == []
    assert e.exempt == [{"rule": "agent", "why": "tracker_blocked"}]
    # an agent on it still shows, a second open issue still needs one, and a closed or ignored one says nothing
    assert ev(task(), [blocked, gh, item("kanban", "in_progress")], docs=DESIGN_PLAN).exempt == []
    assert missing(task(), [blocked, TRACKER, gh], docs=DESIGN_PLAN) == ["agent"]
    assert missing(task(), [blocked, item("github-issues", "done"), gh], docs=DESIGN_PLAN) == []
    assert missing(task(), [TRACKER, item("github-issues", "blocked", filing="ignored"), gh], docs=DESIGN_PLAN) == ["agent"]


def test_in_progress_needs_agent():
    gh = item("github", "in_progress")
    base = [TRACKER, gh]
    assert "agent" in missing(task(), base, docs=DESIGN_PLAN)
    assert missing(task(), base + [item("kanban", "blocked")], docs=DESIGN_PLAN) == []
    assert missing(task(), base + [item("orca", "in_progress", external_id="helper#3")], docs=DESIGN_PLAN) == []
    assert missing(task(), base + [item("orca", "todo", external_id="helper#3/w1")], docs=DESIGN_PLAN) == []
    assert missing(task(), base + [item("paperclip", "todo", external_id="OPS-1")], docs=DESIGN_PLAN) == []
    assert missing(task(), base + [item("paperclip", "todo", external_id="approval:abc")],
                   docs=DESIGN_PLAN) == ["agent"]
    e = ev(task(), base + [item("kanban", "blocked", external_id="t_1")], docs=DESIGN_PLAN)
    assert e.checks[-1] == {"rule": "agent", "ok": True, "ref": "kanban:t_1"}


def test_owner_work_skips_agent():
    e = ev(task(owner="human:owner"), [item("github-issues", "in_progress")], docs=DESIGN_PLAN)
    assert e.stage == "in_progress"
    assert "agent" not in e.missing and "agent" not in rules(e)
    assert e.exempt == [{"rule": "agent", "why": "owner_work"}]


def test_review_code_needs_pr():
    e = ev(task(work_kind="code", **AWAITING), [], docs=DESIGN_PLAN)
    assert e.stage == "review" and e.missing[-1] == "pr"
    assert missing(task(work_kind="code"), [TRACKER, item("github", "review", external_id="acme/app#3")],
                   docs=DESIGN_PLAN) == []
    # a github link makes an unset kind code
    e = ev(task(), [TRACKER, item("github", "review", external_id="acme/app#3")], docs=DESIGN_PLAN)
    assert e.checks[-1] == {"rule": "pr", "ok": True, "ref": "github:acme/app#3"}


def test_review_other_needs_artifact():
    art = doc("artifact", "https://acme.test/render")
    assert missing(task(work_kind="other", **AWAITING), [], docs=DESIGN_PLAN + [art], has_repo=False) == []
    assert missing(task(work_kind="other", **AWAITING), [], docs=DESIGN_PLAN, has_repo=False) == ["artifact"]
    # an epic's artifact is not the task's
    assert missing(task(work_kind="other", epic_id=3, **AWAITING), [], docs=DESIGN_PLAN, epic_docs=[art],
                   has_repo=False) == ["artifact"]


def test_review_unknown_kind():
    assert missing(task(**AWAITING), [], docs=DESIGN_PLAN, has_repo=False) == ["pr_or_artifact"]
    e = ev(task(**AWAITING), [], docs=DESIGN_PLAN + [doc("artifact", "out.md")], has_repo=False)
    assert e.missing == []
    assert e.checks[-1] == {"rule": "pr_or_artifact", "ok": True, "ref": "out.md", "from": "task"}


def test_live_rules_only_at_their_stage():
    e = ev(task(), [TRACKER, item("github", "review")], docs=DESIGN_PLAN)
    assert e.stage == "review" and "agent" not in rules(e)
    e = ev(task(), [TRACKER, item("kanban", "in_progress")], docs=DESIGN_PLAN)
    assert e.stage == "in_progress" and not {"pr", "artifact", "pr_or_artifact"} & set(rules(e))


def test_durable_rules_carry_forward():
    assert missing(task(), [TRACKER, item("github", "review")]) == ["design_or_plan"]
    assert missing(task(), [item("github", "review")], docs=DESIGN_PLAN) == ["tracker"]


def test_ignored_and_canceled_links_are_not_evidence():
    links = [item("github-issues", "todo", filing="ignored"), item("kanban", "canceled"),
             item("github", "in_progress")]
    e = ev(task(), links, docs=DESIGN_PLAN)
    assert e.stage == "in_progress"
    assert e.missing == ["tracker", "agent"]
    # a canceled PR is no pull request
    assert missing(task(), [TRACKER, item("github", "canceled"), item("kanban", "review")],
                   docs=DESIGN_PLAN) == ["pr"]


def test_no_repo_skips_tracker():
    e = ev(task(), [], parked=True, has_repo=False)
    assert e.checks == [] and e.missing == []
    assert e.exempt == [{"rule": "tracker", "why": "no_repo"}]


def test_before_rules():
    t = task(created_at=100)
    links = [item("github", "review")]
    e = ev(t, links, since=200)
    assert e.missing == []
    assert e.exempt == [{"rule": r, "why": "before_rules"} for r in ("tracker", "design_or_plan")]
    assert ev(t, links, since=None).missing == ["tracker", "design_or_plan"]
    assert ev(t, links, since=100).missing == ["tracker", "design_or_plan"]
    # the live rules still apply
    assert ev(task(created_at=100, status="in_progress"), [], since=200).missing == ["agent"]


def test_decision_task_has_no_evidence():
    assert ev(task(reply_code="D-1"), parked=True) is None
    assert ev(task(reply_code="D-1", status="in_progress")) is None
    assert ev(task(status="done", done_confirmed_at=1)) is None


def test_missing_order():
    assert missing(task(**AWAITING), []) == ["tracker", "design_or_plan", "pr_or_artifact"]
    assert evidence.RULES == ("tracker", "design_or_plan", "agent", "pr", "artifact")


def test_labels():
    assert evidence.LABELS == {
        "tracker": "No tracker issue linked",
        "design_or_plan": "No design or plan note linked",
        "agent": "No agent linked to the running work",
        "pr": "No pull request linked",
        "artifact": "No artifact linked",
        "pr_or_artifact": "No pull request or artifact linked",
        "owner_work": "Done by the owner: no agent needed",
        "no_repo": "This project has no repo: no tracker issue needed",
        "before_rules": "Created before the evidence rules",
        "no_epic": "Fits no epic: no design or plan needed",
        "collection": "Its epic is a collection of small fixes: no design or plan needed",
        "tracker_blocked": "Its tracker issue is blocked: no agent needed",
    }


def test_web_labels_mirror_the_worker_labels():
    """web/src/evidence.ts EVIDENCE_LABELS says what evidence.LABELS says, code by code."""
    import re
    from pathlib import Path
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "evidence.ts").read_text()
    block = ts.split("export const EVIDENCE_LABELS", 1)[1].split("\n}", 1)[0]
    assert dict(re.findall(r"^\s*(\w+): '([^']*)',", block, re.M)) == evidence.LABELS
