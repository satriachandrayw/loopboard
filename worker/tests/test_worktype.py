"""Change type rules (docs/design-filing-format.md): labels, then a PR's commit prefix, then the AI pass;
a manual value is never overwritten."""
import json

import pytest

from loopboard import worktype as wt


@pytest.mark.parametrize("labels,expected", [
    (["bug"], "bug"), (["enhancement", "ready-for-agent"], "enhancement"), (["Tech-Debt"], "tech-debt"),
    (["chore"], "chore"), (["security"], "security"), (["bug", "security"], "security"),
    (["feature"], "enhancement"), (["bugs"], "bug"), (["documentation"], "chore"), (["dependencies"], "chore"),
    (["needs-triage"], None), ([], None), (None, None), (["bug", "enhancement"], None),
])
def test_from_labels(labels, expected):
    assert wt.from_labels(labels) == expected


@pytest.mark.parametrize("title,expected", [
    ("feat: checkout page", "enhancement"), ("feat(web)!: new nav", "enhancement"), ("fix: crash on save", "bug"),
    ("fix(LOOPBOARD-E11): x", "bug"), ("refactor: split reads", "tech-debt"), ("perf: faster board", "tech-debt"),
    ("chore: tidy", "chore"), ("docs(paperclip): sync routine rev 13", "chore"), ("ci: cache uv", "chore"),
    ("build: bump vite", "chore"), ("security: rotate keys", "security"), ("fix(security): escape html", "security"),
    ("Fix: capital prefix", "bug"), ("[DEMO-1] fix: keyed title", "bug"), ("Bump vite from 7.1 to 7.2", None),
    ("Add a checkout page", None), ("feature: not conventional", None), ("revert: feat x", None),
])
def test_from_title(title, expected):
    assert wt.from_title(title) == expected


def item(source, title="x", labels=None, iid=1):
    return {"id": iid, "source": source, "title": title, "labels": json.dumps(labels) if labels is not None else None,
            "filing": "standalone", "status_category": "review"}


def test_rule_for_task_label_beats_prefix():
    items = [item("github", "feat: new page", iid=2), item("github-issues", "Page", ["bug"], iid=1)]
    assert wt.rule_for(items) == ("bug", "label")


def test_rule_for_task_pr_prefix_and_pr_security_label():
    assert wt.rule_for([item("github", "fix: crash")]) == ("bug", "commit_prefix")
    assert wt.rule_for([item("github", "fix: crash", ["security"])]) == ("security", "label")
    # the oldest PR with a prefix wins; kanban titles and ignored links never count
    assert wt.rule_for([item("github", "Update readme", iid=1), item("github", "refactor: x", iid=2),
                        item("github", "feat: y", iid=3)]) == ("tech-debt", "commit_prefix")
    assert wt.rule_for([item("kanban", "fix: card title")]) is None
    # the task's own summary is the last rule: a PR prefix wins over it
    assert wt.rule_for([item("kanban", "x")], "feat: deliver the workspace") == ("enhancement", "commit_prefix")
    assert wt.rule_for([item("github", "fix: crash")], "feat: x") == ("bug", "commit_prefix")
    assert wt.rule_for([{**item("github", "fix: x"), "filing": "ignored"}]) is None


def task(tid=1, **kw):
    base = {"id": tid, "key": f"DEMO-{tid}", "summary": "Do a thing", "description": "Why.", "goal": None,
            "change_type": None, "change_type_source": None, "change_type_confidence": None, "reply_code": None}
    return {**base, **kw}


def test_plan_sets_rule_values_and_never_touches_manual():
    tasks = [task(1), task(2, change_type="chore", change_type_source="manual"),
             task(3, change_type="enhancement", change_type_source="ai", change_type_confidence=0.7),
             task(4, change_type="bug", change_type_source="commit_prefix")]
    links = {1: [item("github", "fix: a")], 2: [item("github", "fix: b")], 3: [item("github", "fix: c")],
             4: [item("github", "Update copy")]}
    p = wt.plan_rules(tasks, links)
    assert p.changes == {1: ("bug", "commit_prefix", None), 3: ("bug", "commit_prefix", None)}
    assert p.need_ai == []  # 4 keeps its rule value when the rule no longer applies


def test_plan_lists_untyped_tasks_for_the_ai_but_not_decision_tasks():
    p = wt.plan_rules([task(1), task(2, reply_code="D-1"), task(3, change_type="bug", change_type_source="ai")], {})
    assert p.changes == {} and p.need_ai == [1]


def test_clef_body_and_parse():
    body = wt.clef_body("Title: Fix login\nDescription: It crashes")
    q = body["questions"]["change_type"]
    assert body["model"] == "clef-flash" and q["type"] == "choice"
    assert set(q["criteria"]) == {"enhancement", "bug", "tech-debt", "chore", "security", "unclear"}
    assert "Fix login" in body["state"]
    ans = {"answers": {"change_type": {"type": "choice", "choice": "bug",
                                        "probabilities": {"bug": 0.91, "enhancement": 0.05, "unclear": 0.04}}}}
    assert wt.parse_clef(ans) == ("bug", 0.91)
    # unclear wins: the best real type with its own (low) probability, so the task is not asked again
    ans = {"answers": {"change_type": {"type": "choice", "choice": "unclear",
                                        "probabilities": {"unclear": 0.6, "chore": 0.25, "bug": 0.15}}}}
    assert wt.parse_clef(ans) == ("chore", 0.25)
    assert wt.parse_clef({"result": ans}) == ("chore", 0.25)
    assert wt.parse_clef({}) is None and wt.parse_clef({"answers": {}}) is None


def test_state_text_is_capped():
    t = task(1, summary="S" * 300, description="D" * 5000)
    s = wt.state_text(t)
    assert s.startswith("Title: S") and len(s) <= wt.STATE_MAX


def test_class_of():
    assert wt.class_of("enhancement") == "initiative"
    assert [wt.class_of(x) for x in ("bug", "tech-debt", "chore", "security")] == ["operational"] * 4
    assert wt.class_of(None) is None
