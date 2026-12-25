"""Paperclip issues and pending approvals, read through side-effect-free routes only: source `paperclip`
(docs/design-lifecycle-connectors.md, Part 4)."""
import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from loopboard_connectors import cli, paperclip
from loopboard_connectors.contract import Item, SourceError
from loopboard_connectors.runs import Skips

FIX = Path(__file__).parent / "fixtures" / "paperclip"
NOW = 1_800_000_000  # 2027-01-15T08:00:00Z
C = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
KEY = "pcp_board_readonly_secret"
TOKEN = "lb_papercliptoken"
ISSUE_URL = "https://paperclip.example.test/OPS/issues/{identifier}"


def iid(n):
    return f"00000000-0000-4000-8000-0000000b{n:04d}"


class Recorder:
    """A getter answering from a replay dir, recording every (path, query) it is asked for."""

    def __init__(self, d=FIX, activity=None):
        self.calls = []
        self._replay = paperclip.replay_getter(d)
        self._activity = activity

    def __call__(self, path, query):
        self.calls.append((path, dict(query)))
        if self._activity is not None and path.endswith("/activity") and path.startswith("/api/companies/"):
            return self._activity
        return self._replay(path, query)


def collect(get=None, state=None, **over):
    kw = dict(companies={C: "DEMO"}, human="owner", scope="non_routine", extra=(), issue_url=ISSUE_URL,
              closed_days=14, now=NOW)
    kw.update(over)
    return paperclip.collect(get or Recorder(), state=state or {}, **kw)


def by_id(result):
    return {i.external_id: i for i in result.items}


# --- route allowlist ---

ALLOWED = [
    (f"/api/companies/{C}/activity", {"limit": "500"}),
    (f"/api/companies/{C}/activity", {"limit": "500", "entityType": "issue"}),
    (f"/api/companies/{C}/approvals", {"status": "pending"}),
    (f"/api/companies/{C}/agents", {}),
    (f"/api/issues/{iid(7)}/activity", {}),
]


@pytest.mark.parametrize("path,query", ALLOWED)
def test_allowlist_accepts_the_proven_routes(path, query):
    paperclip.check_route("GET", path, query)


@pytest.mark.parametrize("method,path,query", [
    ("GET", f"/api/companies/{C}/issues", {}),
    ("GET", f"/api/companies/{C}/issues", {"status": "todo"}),
    ("GET", f"/api/issues/{iid(1)}", {}),
    ("GET", f"/api/issues/{iid(1)}/recovery-actions", {}),
    ("GET", f"/api/issues/{iid(1)}/heartbeat-context", {}),
    ("GET", f"/api/issues/{iid(1)}/comments", {"breakGlass": "true"}),
    ("GET", f"/api/issues/{iid(1)}/activity", {"breakGlass": "true"}),
    ("GET", f"/api/companies/{C}/activity", {"limit": "500", "breakGlass": "true"}),
    ("GET", f"/api/companies/{C}/activity", {"limit": "100"}),
    ("GET", f"/api/companies/{C}/activity", {}),
    ("GET", f"/api/companies/{C}/activity", {"limit": "500", "entityType": "agent"}),
    ("GET", f"/api/companies/{C}/activity\n", {"limit": "500"}),
    ("GET", f"/api/companies/{C}/activity/", {"limit": "500"}),
    ("GET", "/api/companies/x/activity", {"limit": "500"}),
    ("GET", f"/api/companies/{C}/../issues/activity", {"limit": "500"}),
    ("GET", "/api/companies/0000000A-0000-4000-8000-000000000001/agents", {}),
    ("GET", f"/api/companies/{C}/approvals", {}),
    ("GET", f"/api/companies/{C}/approvals", {"status": "approved"}),
    ("GET", f"/api/companies/{C}/agents", {"limit": "5"}),
    ("GET", "/api/issues/OPS-1/activity", {}),
    ("GET", f"https://evil.example.test/api/companies/{C}/agents", {}),
    ("POST", f"/api/companies/{C}/agents", {}),
    ("POST", f"/api/issues/{iid(1)}/activity", {}),
    ("DELETE", f"/api/companies/{C}/approvals", {"status": "pending"}),
    ("GET", f"/api/companies/{C}/agents?limit=5", {}),
])
def test_allowlist_refuses_forbidden_routes(method, path, query):
    with pytest.raises(SourceError, match="refused paperclip route"):
        paperclip.check_route(method, path, query)


def test_collect_checks_every_route_before_the_getter():
    calls = []

    def get(path, query):
        calls.append(path)
        return []
    with pytest.raises(SourceError, match="refused paperclip route"):
        collect(get, companies={"x/../issues": "DEMO"})
    assert calls == []


def test_http_getter_refuses_before_any_request():
    opened = []

    class Opener:
        def open(self, *a, **k):
            opened.append(a)
            raise AssertionError("no request may be made")
    get = paperclip.http_getter("https://paperclip.example.test", KEY, opener=Opener())
    with pytest.raises(SourceError, match="refused paperclip route"):
        get(f"/api/companies/{C}/issues", {})
    assert opened == []


# --- mapping ---

@pytest.mark.parametrize("status,cat", [
    ("backlog", "backlog"), ("todo", "todo"), ("in_progress", "in_progress"), ("in_review", "review"),
    ("done", "done"), ("blocked", "blocked"), ("cancelled", "canceled")])
def test_status_mapping(status, cat):
    assert paperclip.CATEGORY[status] == cat


def test_an_unknown_status_costs_only_that_issue():
    state = {"issues": {iid(1): {"identifier": "OPS-1", "title": "T", "status": "parked", "company_id": C,
                                 "assignee_agent_id": None, "last_activity_at": NOW - 60, "closed_at": None,
                                 "created_seen": True}}}
    skips = Skips()
    r = collect(Recorder(activity=[]), state=state, skips=skips)
    assert skips.reasons == {"OPS-1": "unknown status: parked"}
    assert "OPS-1" not in by_id(r) and by_id(r)  # the approvals still go


def test_issue_items_from_the_feed():
    r = collect()
    items = by_id(r)
    assert set(items) == {"OPS-1", "OPS-2", "OPS-3", "OPS-4", "OPS-7", "approval:a0000001-0000-4000-8000-00000000d001",
                          "approval:a0000002-0000-4000-8000-00000000d002"}
    one = items["OPS-1"]
    assert (one.source, one.title, one.url, one.status_category, one.raw_status) == (
        "paperclip", "Fix the login page (mobile)", "https://paperclip.example.test/OPS/issues/OPS-1",
        "in_progress", "in_progress")
    assert (one.owner, one.waiting_on, one.project_key, one.own_task, one.task_refs) == (
        "agent:builder", "agent:builder", "DEMO", True, ["OPS-1"])
    assert one.last_activity_at == "2027-01-15T07:00:00Z"  # the comment row bumps the time only
    two = items["OPS-2"]  # the echoed status row without a transition does not move it
    assert (two.status_category, two.owner, two.waiting_on) == ("backlog", "agent:QA-Reviewer", "agent:QA-Reviewer")
    assert (items["OPS-3"].status_category, items["OPS-3"].waiting_on) == ("done", None)
    four = items["OPS-4"]  # a recovery resolution logs status with _previous, no changes
    assert (four.status_category, four.blocked_reason) == ("blocked", "other")
    for i in r.items:
        Item(**{**i.__dict__})  # a plain contract item
        assert i.task_key is None and i.epic_key is None


def test_unassigned_open_issue_waits_on_the_source():
    state = {"issues": {iid(1): {"identifier": "OPS-1", "title": "T", "status": "todo", "company_id": C,
                                 "assignee_agent_id": None, "last_activity_at": NOW - 60, "closed_at": None,
                                 "created_seen": True}}}
    (i,) = [x for x in collect(Recorder(activity=[]), state=state).items if x.external_id == "OPS-1"]
    assert (i.owner, i.waiting_on) == (None, "source:paperclip")


def test_closed_issues_are_sent_for_closed_days():
    items = by_id(collect())
    assert "OPS-3" in items  # done a day ago
    assert "OPS-5" not in items  # cancelled 20 days ago
    assert "OPS-3" not in by_id(collect(now=NOW + 15 * 86400))


def test_refs_only_for_identifier_shaped_ids():
    state = {"issues": {iid(1): {"identifier": "ops-1", "title": "T", "status": "todo", "company_id": C,
                                 "assignee_agent_id": None, "last_activity_at": NOW - 60, "closed_at": None,
                                 "created_seen": True}}}
    (i,) = [x for x in collect(Recorder(activity=[]), state=state).items if x.external_id == "ops-1"]
    assert i.task_refs is None


def test_payload_carries_task_refs_and_other_payloads_do_not():
    r = collect()
    assert by_id(r)["OPS-1"].to_payload()["task_refs"] == ["OPS-1"]
    plain = Item(source="github", external_id="a/b#1", title="t", url=None, status_category="todo",
                 raw_status="open", owner=None, waiting_on="source:github", blocked_reason=None, next_step=None,
                 project_key=None, epic_key=None, last_activity_at="2027-01-15T07:00:00Z")
    assert "task_refs" not in plain.to_payload()


# --- the feed and its state ---

def test_feed_stops_at_last_seen_and_updates_state(tmp_path):
    first = collect()
    assert first.stats["activity_rows"] == 17 and first.gap is False
    assert first.state["companies"][C]["last_seen"] == "2027-01-15T07:00:00.000Z"
    second = collect(Recorder(FIX / "run2"), state=first.state)
    assert second.stats["activity_rows"] == 3  # the two rows already seen are skipped
    items = by_id(second)
    assert items["OPS-1"].status_category == "review"
    assert (items["OPS-6"].status_category, items["OPS-6"].title) == ("blocked", "Renew the domain")
    assert second.state["companies"][C]["last_seen"] == "2027-01-15T07:40:00.000Z"
    assert first.state["companies"][C]["last_seen"] == "2027-01-15T07:00:00.000Z"  # never mutated in place
    path = tmp_path / "state.json"
    paperclip.save_state(path, second.state)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert paperclip.load_state(path) == json.loads(json.dumps(second.state))


def test_same_second_rows_are_not_lost():
    first = collect()
    same = dict(json.loads((FIX / "activity.json").read_text())[0])  # newest row's timestamp, new id
    same.update(id="00000000-0000-4000-8000-0000000c0999", action="issue.updated",
                entityId=iid(3), details={"identifier": "OPS-3", "changes": {"status": {"from": "done", "to": "todo"}}})
    r = collect(Recorder(activity=[same, *json.loads((FIX / "activity.json").read_text())]), state=first.state)
    assert r.stats["activity_rows"] == 1 and by_id(r)["OPS-3"].status_category == "todo"


def full_page(start, issue=1):
    return [{"id": f"00000000-0000-4000-8000-0000000e{n:04d}", "companyId": C, "actorType": "agent",
             "actorId": "a", "action": "issue.comment_added", "entityType": "issue", "entityId": iid(issue),
             "agentId": None, "runId": None, "responsibleUserId": None, "details": {},
             "createdAt": f"2027-01-15T07:{59 - n // 10:02d}:{59 - (n % 10):02d}.000Z"} for n in range(start, 500)]


def test_activity_gap_is_detected():
    first = collect()
    r = collect(Recorder(activity=full_page(0)), state=first.state)
    assert r.gap is True and r.stats["gap_companies"] == ["DEMO"]
    r = collect(Recorder(activity=full_page(1)), state=first.state)  # 499 rows: the whole feed was read
    assert r.gap is False


def test_first_run_has_no_gap():
    assert collect(Recorder(activity=full_page(0, issue=7))).gap is False


def test_backfill_uses_issue_activity_only():
    rec = Recorder()
    r = collect(rec)
    paths = [p for p, _ in rec.calls]
    assert sorted(p for p in paths if p.startswith("/api/issues/")) == [
        f"/api/issues/{iid(7)}/activity", f"/api/issues/{iid(8)}/activity"]
    for p, q in rec.calls:
        paperclip.check_route("GET", p, q)
    seven = by_id(r)["OPS-7"]
    assert (seven.title, seven.status_category) == ("Migrate the billing tables", "review")
    assert "OPS-8" not in by_id(r)  # a routine issue: no issue.created row
    assert r.stats["backfilled"] == 2
    rec2 = Recorder(FIX / "run2")
    collect(rec2, state=r.state)
    assert not [p for p, _ in rec2.calls if p.startswith("/api/issues/")]  # never fetched again


# --- scope ---

def test_scope_non_routine_vs_v1():
    first = collect()
    assert {"OPS-1", "OPS-2", "OPS-3", "OPS-4", "OPS-7"} <= set(by_id(first))
    v1 = by_id(collect(scope="v1", extra=("OPS-2",)))
    issues = {k for k in v1 if not k.startswith("approval:")}
    assert issues == {"OPS-2", "OPS-4"}  # in extra, or turned blocked
    assert {k for k in v1 if k.startswith("approval:")} == {k for k in by_id(first) if k.startswith("approval:")}


# --- approvals ---

def test_approvals_become_asks_and_close():
    first = collect()
    items = by_id(first)
    budget = items["approval:a0000001-0000-4000-8000-00000000d001"]
    assert (budget.title, budget.question, budget.reply_code, budget.waiting_on, budget.status_category) == (
        "Approve the launch budget", "Approve the launch budget", "pc:a0000001", "human:owner", "todo")
    assert budget.answer_how == "Approve or reject it on the Paperclip board."
    assert (budget.project_key, budget.own_task, budget.task_refs) == ("DEMO", None, None)
    assert items["approval:a0000002-0000-4000-8000-00000000d002"].question == "Hire agent: designer"
    second = collect(Recorder(FIX / "run2"), state=first.state)
    closed = by_id(second)["approval:a0000001-0000-4000-8000-00000000d001"]
    assert (closed.status_category, closed.waiting_on, closed.raw_status) == ("done", None, "resolved")
    third = collect(Recorder(FIX / "run2"), state=second.state)
    assert "approval:a0000001-0000-4000-8000-00000000d001" not in by_id(third)  # sent once
    assert "approval:a0000002-0000-4000-8000-00000000d002" in by_id(third)


def test_unmapped_company_skipped():
    first = collect()
    state = json.loads(json.dumps(first.state))
    for v in state["issues"].values():
        v["company_id"] = OTHER
    rec = Recorder(activity=[])
    r = collect(rec, state=state)
    assert not [i for i in r.items if not i.external_id.startswith("approval:")]
    assert all(OTHER not in p for p, _ in rec.calls)
    assert collect(Recorder(), companies={}).items == []


# --- per-project mapping ---

P = "00000000-0000-4000-8000-0000000f0001"
P2 = "00000000-0000-4000-8000-0000000f0002"


def ws(issue, project, n=1, company=C):
    return {"id": f"00000000-0000-4000-8000-0000000d{n:04d}", "companyId": company, "projectId": project,
            "sourceIssueId": issue, "mode": "isolated_workspace", "status": "active"}


class WsRecorder(Recorder):
    """Also answers the execution-workspace list, ignoring its filter like a careless server would."""

    def __init__(self, workspaces, d=FIX, activity=None):
        super().__init__(d, activity)
        self.workspaces = workspaces

    def __call__(self, path, query):
        if path.endswith("/execution-workspaces"):
            self.calls.append((path, dict(query)))
            return list(self.workspaces)
        return super().__call__(path, query)


def test_allowlist_accepts_the_active_workspace_list_for_one_project():
    paperclip.check_route("GET", f"/api/companies/{C}/execution-workspaces", {"projectId": P, "status": "active"})


@pytest.mark.parametrize("query", [
    {}, {"projectId": P}, {"status": "active"}, {"projectId": "x", "status": "active"},
    {"projectId": P.upper(), "status": "active"}, {"projectId": P + "\n", "status": "active"},
    {"projectId": P, "status": "archived"}, {"projectId": P, "status": "active", "summary": "true"},
    {"projectId": P, "status": "active", "issueId": iid(1)}, {"projectId": [P], "status": "active"}])
def test_allowlist_refuses_other_workspace_list_queries(query):
    with pytest.raises(SourceError, match="refused paperclip route"):
        paperclip.check_route("GET", f"/api/companies/{C}/execution-workspaces", query)


def test_no_projects_configured_never_reads_workspaces():
    rec = Recorder()
    collect(rec)
    assert not [p for p, _ in rec.calls if "execution-workspaces" in p]


def test_a_mapped_project_overrides_the_company_key():
    rec = WsRecorder([ws(iid(1), P, 1), ws(iid(2), P2, 2), ws(None, P, 3)])
    r = collect(rec, projects={P: "WEB"})
    items = by_id(r)
    assert items["OPS-1"].project_key == "WEB"
    assert items["OPS-2"].project_key == "DEMO"  # its project is not mapped
    assert items["OPS-3"].project_key == "DEMO"  # no workspace yet: the company key
    assert items["approval:a0000001-0000-4000-8000-00000000d001"].project_key == "DEMO"
    assert [(p, q) for p, q in rec.calls if "execution-workspaces" in p] == [
        (f"/api/companies/{C}/execution-workspaces", {"projectId": P, "status": "active"})]
    for p, q in rec.calls:
        paperclip.check_route("GET", p, q)


def test_the_project_an_issue_was_seen_in_is_kept():
    first = collect(WsRecorder([ws(iid(1), P)]), projects={P: "WEB"})
    second = collect(WsRecorder([], d=FIX / "run2"), state=first.state, projects={P: "WEB"})
    assert by_id(second)["OPS-1"].project_key == "WEB"
    assert first.state["issue_projects"] == {iid(1): P}


def test_workspace_rows_for_another_company_are_ignored():
    r = collect(WsRecorder([ws(iid(1), P, company=OTHER)]), projects={P: "WEB"})
    assert by_id(r)["OPS-1"].project_key == "DEMO"


def test_an_issue_moved_to_a_mapped_project_follows_it():
    rows = json.loads((FIX / "activity.json").read_text())
    move = dict(rows[0])
    move.update(id="00000000-0000-4000-8000-0000000c0998", action="issue.updated", entityId=iid(3),
                details={"identifier": "OPS-3", "changes": {"projectId": {"from": None, "to": P}}})
    r = collect(WsRecorder([], activity=[move, *rows]), projects={P: "WEB"})
    assert by_id(r)["OPS-3"].project_key == "WEB"


# --- issue text (send_body) ---

BOOT = f"/api/companies/{C}/issues/chat-bootstrap"


def created(n, at="2027-01-14T08:00:00.000Z", **details):
    return {"id": f"c{n}", "companyId": C, "entityType": "issue", "entityId": iid(n), "action": "issue.created",
            "createdAt": at, "details": {"identifier": f"OPS-{n}", "title": f"Issue {n}", "status": "todo", **details}}


def updated(n, at, **details):
    return {**created(n, at), "id": f"u{n}{at}", "action": "issue.updated",
            "details": {"identifier": f"OPS-{n}", **details}}


class Board:
    """The company feed plus the chat bootstrap route, which answers only for `texts` (issue number -> text)."""

    def __init__(self, rows, texts):
        self.rows, self.texts, self.asked = rows, {iid(n): t for n, t in texts.items()}, []

    def __call__(self, path, query):
        if path == BOOT:
            ids = query["ids"].split(",")
            self.asked.append(ids)
            return {"items": [{"ref": u, "issue": {"id": u, "description": self.texts[u]},
                               "recentComments": {"comments": [{"body": "SECRET-COMMENT"}]}}
                              for u in ids if u in self.texts]}
        return self.rows if path.endswith("/activity") else []


def test_allowlist_accepts_the_chat_bootstrap_for_up_to_ten_issues():
    paperclip.check_route("GET", BOOT, {"ids": iid(1)})
    paperclip.check_route("GET", BOOT, {"ids": ",".join(iid(n) for n in range(10))})


@pytest.mark.parametrize("path,query", [
    (BOOT, {}),
    (BOOT, {"ids": ""}),
    (BOOT, {"ids": "OPS-1"}),
    (BOOT, {"ids": iid(1) + ","}),
    (BOOT, {"ids": iid(1) + "\n"}),
    (BOOT, {"ids": ",".join(iid(n) for n in range(11))}),
    (BOOT, {"ids": iid(1), "breakGlass": "true"}),
    (BOOT + "/", {"ids": iid(1)}),
    (f"/api/issues/{iid(1)}/chat-bootstrap", {}),
    (f"/api/companies/{C}/issues", {"ids": iid(1)}),
])
def test_allowlist_refuses_other_chat_bootstrap_queries(path, query):
    with pytest.raises(SourceError, match="refused paperclip route"):
        paperclip.check_route("GET", path, query)


def test_issue_text_is_read_only_with_send_body():
    board = Board([created(1)], {1: "Uploads fail."})
    r = collect(board)
    assert board.asked == [] and "body" not in by_id(r)["OPS-1"].to_payload() and "texts" not in r.stats
    r = collect(board, send_body=True)
    assert by_id(r)["OPS-1"].to_payload()["body"] == "Uploads fail." and r.stats["texts"] == 1
    assert "SECRET-COMMENT" not in json.dumps([i.to_payload() for i in r.items]) + json.dumps(r.state)
    assert "Uploads fail." not in json.dumps(r.state)


def test_issue_text_is_read_once_and_again_after_an_edit():
    board = Board([created(1), created(2)], {1: "One.", 2: None})
    first = collect(board, send_body=True)
    assert {k: i.body for k, i in by_id(first).items()} == {"OPS-1": "One.", "OPS-2": ""}
    board.rows = [updated(1, "2027-01-15T07:00:00.000Z", changes={"status": {"from": "todo", "to": "in_progress"}}),
                  *board.rows]
    second = collect(board, state=first.state, send_body=True)
    assert len(board.asked) == 1 and by_id(second)["OPS-1"].body is None  # no edit: the Worker keeps its text
    board.rows = [updated(1, "2027-01-15T07:30:00.000Z", changes={"description": {"from": "One.", "to": "New."}}),
                  *board.rows]
    board.texts[iid(1)] = "New."
    third = collect(board, state=second.state, send_body=True)
    assert board.asked[1:] == [[iid(1)]] and by_id(third)["OPS-1"].body == "New."


def test_issues_seen_before_the_switch_get_their_text():
    board = Board([created(1)], {1: "One."})
    r = collect(board, state=collect(board).state, send_body=True)
    assert by_id(r)["OPS-1"].body == "One."


def test_an_issue_the_key_cannot_see_is_sent_without_text_and_tried_again():
    board = Board([created(1), created(2)], {1: "One."})
    r = collect(board, send_body=True)
    assert by_id(r)["OPS-2"].body is None
    collect(board, state=r.state, send_body=True)
    assert board.asked[1] == [iid(2)]


def test_issue_texts_are_read_in_tens_open_ones_first_up_to_the_cap(monkeypatch):
    monkeypatch.setattr(paperclip, "TEXT_MAX", 12)
    rows = [created(n, status="done" if n == 1 else "todo") for n in range(1, 15)]
    board = Board(rows, {n: f"Text {n}." for n in range(1, 15)})
    r = collect(board, send_body=True)
    assert [len(x) for x in board.asked] == [10, 2] and iid(1) not in sum(board.asked, [])
    r = collect(board, state=r.state, send_body=True)
    assert board.asked[2] == [iid(9), iid(1)]  # by identifier ("OPS-9" last), closed ones after


@pytest.mark.parametrize("answer", [
    [], {"items": None}])
def test_an_unexpected_text_answer_fails_the_run(answer):
    board = Board([created(1)], {})
    with pytest.raises(SourceError, match=r"unexpected Paperclip response \(chat bootstrap\)"):
        collect(lambda p, q: answer if p == BOOT else board(p, q), send_body=True)


@pytest.mark.parametrize("answer", [
    {"items": [{"ref": "x"}]}, {"items": [{"issue": {"id": iid(9), "description": "x"}}]},
    {"items": [{"issue": {"id": iid(1), "description": 5}}]}])
def test_one_unexpected_text_row_is_sent_without_text_and_reported(answer):
    board, skips = Board([created(1)], {}), Skips()
    r = collect(lambda p, q: answer if p == BOOT else board(p, q), send_body=True, skips=skips)
    assert by_id(r)["OPS-1"].body is None and len(skips) == 1
    assert not r.state["issues"][iid(1)].get("text_read")  # asked again next run


# --- project_only: a company whose other work is private ---

class Private(Board):
    """A Board whose chat bootstrap also says which project each issue is in (`where`: issue number -> project)."""

    def __init__(self, rows, where, texts=None):
        super().__init__(rows, texts or {n: f"Text {n}." for n in where})
        self.where, self.paths = {iid(n): p for n, p in where.items()}, []

    def __call__(self, path, query):
        self.paths.append(path)
        data = super().__call__(path, query)
        if path == BOOT:
            for row in data["items"]:
                row["issue"]["projectId"] = self.where[row["issue"]["id"]]
        return data


def private(board, state=None, **over):
    return collect(board, state=state, **{"companies": {}, "project_only": [C], "projects": {P: "WEB"}, **over})


def test_project_only_sends_only_the_mapped_projects_issues():
    board = Private([created(1), created(2, title="SECRET-CLIENT"), created(3, title="SECRET-NONE")], {1: P, 2: P2, 3: None})
    r = private(board)
    assert {k: i.project_key for k, i in by_id(r).items()} == {"OPS-1": "WEB"}
    assert r.stats["left_out"] == 2 and r.stats["new_issues_per_day"] == {}
    assert "SECRET" not in json.dumps([i.to_payload() for i in r.items]) + json.dumps(r.stats)
    assert by_id(r)["OPS-1"].body is None  # its text goes only with send_body


def test_project_only_leaves_out_an_issue_whose_project_the_key_cannot_see():
    board = Private([created(1), created(2)], {1: P})
    r = private(board)
    assert list(by_id(r)) == ["OPS-1"] and r.stats["left_out"] == 1


def test_project_only_asks_again_every_run_so_a_missed_move_is_not_sent():
    board = Private([created(1)], {1: P})
    first = private(board)
    board.where[iid(1)] = P2  # moved, and the feed never showed it
    assert by_id(private(board, state=first.state)) == {}


def test_project_only_does_not_trust_an_old_state_or_the_feed_for_the_project():
    state = collect(Board([created(1), created(2)], {})).state  # synced whole before it became project_only
    state["issue_projects"] = {iid(1): P}
    state["issues"][iid(2)]["project_id"] = P
    assert by_id(private(Private([], {1: P2, 2: P2}), state=state)) == {}


def test_project_only_never_reads_or_sends_approvals():
    state = {"approvals": {"a0000001-0000-4000-8000-00000000d001": {"company_id": C, "title": "SECRET", "last_activity_at": 1}}}
    board = Private([created(1)], {1: P})
    r = private(board, state=state)
    assert not [p for p in board.paths if p.endswith(("/approvals", "/execution-workspaces"))]
    assert list(by_id(r)) == ["OPS-1"] and r.state["approvals"] == {}


def test_project_only_skips_old_closed_issues_without_asking():
    board = Private([created(1, at="2026-11-01T08:00:00.000Z", status="done"), created(2)], {2: P})
    r = private(board)
    assert board.asked == [[iid(2)]] and r.stats["left_out"] == 0


def test_project_only_sends_text_with_one_read():
    board = Private([created(1), created(2)], {1: P, 2: P2})
    r = private(board, send_body=True)
    assert by_id(r)["OPS-1"].body == "Text 1." and len(board.asked) == 1 and r.stats["texts"] == 1
    assert by_id(private(board, state=r.state, send_body=True))["OPS-1"].body is None


def test_project_only_leaves_other_companies_as_they_were():
    def get(path, query):
        return Private([], {})(path, query) if OTHER in path else Recorder()(path, query)
    r = collect(get, project_only=[OTHER], projects={})
    assert [i.to_payload() for i in r.items] == [i.to_payload() for i in collect().items]


# --- CLI ---

def test_cli_project_only_counts_what_it_left_out(tmp_path, capsys):
    p = cfg(tmp_path, project_only=[C])
    p.write_text(p.read_text().split("[paperclip.companies]")[0] + f'[paperclip.projects]\n"{P}" = "WEB"\n')
    post = Poster()
    board = Private([created(1), created(2, title="SECRET-CLIENT")], {1: P, 2: P2})
    code, out, _ = run(tmp_path, capsys, get=board, post=post, config=p)
    assert code == 0, out
    assert (summary(out)["by_project"], summary(out)["left_out"]) == ({"WEB": 1}, 1)
    assert "SECRET" not in out + json.dumps([c[1] for c in post.calls])


@pytest.mark.parametrize("only,projects,msg", [
    ([C], True, "a project_only company must not be in [paperclip.companies] too"),
    ([OTHER], False, "project_only needs [paperclip.projects]"),
    (["x"], True, "project_only must be a list of lowercase company ids"),
    (OTHER, True, "project_only must be a list of lowercase company ids")])
def test_bad_project_only_is_a_config_error(tmp_path, capsys, only, projects, msg):
    p = cfg(tmp_path, project_only=only)
    if projects:
        p.write_text(p.read_text() + f'[paperclip.projects]\n"{P}" = "WEB"\n')
    code, out, _ = run(tmp_path, capsys, "--dry-run", "--replay", str(FIX), config=p, env={})
    assert code == 2 and msg in summary(out)["error"]


def test_cli_sends_the_text_once_and_a_dry_run_marks_nothing(tmp_path, capsys):
    board, post, config = Board([created(1)], {1: "One."}), Poster(), cfg(tmp_path, send_body=True)
    code, out, _ = run(tmp_path, capsys, "--dry-run", get=board, post=post, config=config)
    assert code == 0 and summary(out)["texts"] == 1 and post.calls == []
    for texts in (1, 0):
        code, out, _ = run(tmp_path, capsys, get=board, post=post, config=config)
        assert code == 0 and summary(out)["texts"] == texts
    assert [c[1]["items"][0].get("body") for c in post.calls] == ["One.", None]


def test_a_rejected_ingest_sends_the_text_again(tmp_path, capsys):
    from loopboard_connectors.contract import IngestRejected

    def refuse(url, body, headers):
        raise IngestRejected(422)
    board, post, config = Board([created(1)], {1: "One."}), Poster(), cfg(tmp_path, send_body=True)
    assert run(tmp_path, capsys, get=board, post=refuse, config=config)[0] == 3
    assert run(tmp_path, capsys, get=board, post=post, config=config)[0] == 0
    assert post.calls[0][1]["items"][0]["body"] == "One."


def cfg(tmp_path, **over):
    keys = dict(url="https://paperclip.example.test", key_env="PAPERCLIP_READ_KEY", state="state.json",
                issue_url=ISSUE_URL, scope="non_routine")
    keys.update(over)
    body = "".join(f'{k} = {json.dumps(v)}\n' for k, v in keys.items() if v is not None)
    p = tmp_path / "config.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n[general]\nhuman = "owner"\n'
                 f'[paperclip]\n{body}[paperclip.companies]\n"{C}" = "DEMO"\n')
    return p


class Poster:
    def __init__(self):
        self.calls = []

    def __call__(self, url, body, headers):
        payload = json.loads(body)
        self.calls.append((url, payload, headers))
        n = len(payload["items"])
        return {"accepted": n, "created": n, "updated": 0, "own_tasks": 5, "ask_tasks": 2}


def summary(out):
    (line,) = out.strip().splitlines()
    return json.loads(line)


def run(tmp_path, capsys, *extra, get=None, post=None, env=None, config=None):
    argv = ["sync", "paperclip", "--config", str(config or cfg(tmp_path)), *extra]
    code = cli.main(argv, env={"LB_TOKEN": TOKEN, "PAPERCLIP_READ_KEY": KEY} if env is None else env,
                    post=post, paperclip_get=get, now=NOW)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_dry_run_counts_and_writes_no_state(tmp_path, capsys):
    post = Poster()
    code, out, _ = run(tmp_path, capsys, "--dry-run", "--replay", str(FIX), post=post, env={})
    assert code == 0, out
    s = summary(out)
    assert (s["connector"], s["collected"], s["issues"], s["approvals"], s["posts"], s["dry_run"]) == (
        "paperclip", 7, 5, 2, 0, True)
    assert s["by_status"] == {"in_progress": 1, "backlog": 1, "done": 1, "blocked": 1, "review": 1, "todo": 2}
    assert s["by_project"] == {"DEMO": 7}
    assert s["new_issues_per_day"] == {"DEMO": {"2026-12-26": 1, "2027-01-13": 4}}
    assert s["gap"] is False
    assert post.calls == [] and not (tmp_path / "state.json").exists()


def test_sync_posts_then_saves_state(tmp_path, capsys):
    post = Poster()
    code, out, _ = run(tmp_path, capsys, get=Recorder(), post=post)
    assert code == 0, out
    s = summary(out)
    assert (s["collected"], s["posts"], s["own_tasks"], s["ask_tasks"]) == (7, 1, 5, 2)
    url, payload, headers = post.calls[0]
    assert url == "https://lb.example.test/api/ingest" and payload["source"] == "paperclip"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    state = tmp_path / "state.json"
    assert stat.S_IMODE(os.stat(state).st_mode) == 0o600
    assert json.loads(state.read_text())["companies"][C]["last_seen"] == "2027-01-15T07:00:00.000Z"


def test_rejected_ingest_keeps_the_old_state(tmp_path, capsys):
    from loopboard_connectors.contract import IngestRejected

    def post(url, body, headers):
        raise IngestRejected(422)
    code, out, _ = run(tmp_path, capsys, get=Recorder(), post=post)
    assert code == 3 and "HTTP 422" in summary(out)["error"]
    assert not (tmp_path / "state.json").exists()


def test_activity_gap_is_flagged(tmp_path, capsys):
    post = Poster()
    assert run(tmp_path, capsys, get=Recorder(), post=post)[0] == 0
    code, out, _ = run(tmp_path, capsys, get=Recorder(activity=full_page(0)), post=post)
    assert code == 4
    s = summary(out)
    assert s["gap"] is True and s["posts"] == 1 and len(post.calls) == 2  # items still posted
    assert json.loads((tmp_path / "state.json").read_text())["companies"][C]["last_seen"] == "2027-01-15T07:59:59.000Z"


def test_key_never_in_output(tmp_path, capsys):
    def get(path, query):
        raise SourceError(f"paperclip request failed: Bearer {KEY} rejected")
    code, out, err = run(tmp_path, capsys, get=get)
    assert code == 1 and KEY not in out + err and "***" in out
    code, out, err = run(tmp_path, capsys, get=Recorder(), post=Poster())
    assert code == 0 and KEY not in out + err


@pytest.mark.parametrize("over,msg", [
    (dict(url="http://paperclip.example.test"), "[paperclip] url must be https"),
    (dict(url=None), "[paperclip] url is not set"),
    (dict(key_env=None), "[paperclip] key_env is not configured"),
    (dict(state=None), "[paperclip] state is not set"),
    (dict(scope="all"), "[paperclip] scope must be non_routine or v1"),
    (dict(issue_url="https://p.example.test/issues"), "[paperclip] issue_url must contain {identifier}"),
])
def test_config_errors(tmp_path, capsys, over, msg):
    code, out, _ = run(tmp_path, capsys, "--dry-run", config=cfg(tmp_path, **over))
    assert code == 2 and summary(out)["error"].startswith(msg)


def test_missing_key_is_a_config_error(tmp_path, capsys):
    code, out, _ = run(tmp_path, capsys, "--dry-run", env={})
    assert code == 2 and summary(out)["error"] == "Paperclip key environment variable is not set"


def test_bad_company_map_is_a_config_error(tmp_path, capsys):
    p = cfg(tmp_path)
    p.write_text(p.read_text() + '"not-a-uuid" = "DEMO"\n')
    code, out, _ = run(tmp_path, capsys, "--dry-run", "--replay", str(FIX), config=p, env={})
    assert code == 2 and "[paperclip.companies]" in summary(out)["error"]


def test_project_map_counts_by_project(tmp_path, capsys):
    p = cfg(tmp_path)
    p.write_text(p.read_text() + f'[paperclip.projects]\n"{P}" = "WEB"\n')
    code, out, _ = run(tmp_path, capsys, "--dry-run", get=WsRecorder([ws(iid(1), P)]), config=p, env={})
    assert code == 0, out
    assert summary(out)["by_project"] == {"DEMO": 6, "WEB": 1}


@pytest.mark.parametrize("line", ['"not-a-uuid" = "WEB"', f'"{P.upper()}" = "WEB"', f'"{P}" = "web"', f'"{P}" = 3'])
def test_bad_project_map_is_a_config_error(tmp_path, capsys, line):
    p = cfg(tmp_path)
    p.write_text(p.read_text() + f"[paperclip.projects]\n{line}\n")
    code, out, _ = run(tmp_path, capsys, "--dry-run", "--replay", str(FIX), config=p, env={})
    assert code == 2 and "[paperclip.projects]" in summary(out)["error"]


def test_example_config_parses_for_paperclip(tmp_path, capsys):
    example = tmp_path / "config.toml"
    example.write_text((Path(__file__).parent.parent / "config.example.toml").read_text())
    code, out, _ = run(tmp_path, capsys, "--dry-run", "--replay", str(FIX), config=example, env={})
    assert code == 0, out
    assert summary(out)["collected"] == 7


# --- HTTP ---

def _server(responses):
    calls = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, dict(self.headers)))
            status, body, headers = responses[min(len(calls), len(responses)) - 1]
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


def test_http_getter_sends_key_user_agent_and_retries_5xx():
    srv, calls = _server([(502, {}, {}), (200, [{"id": "a"}], {})])
    try:
        get = paperclip.http_getter(f"http://127.0.0.1:{srv.server_port}", KEY, sleep=lambda s: None)
        assert get(f"/api/companies/{C}/approvals", {"status": "pending"}) == [{"id": "a"}]
        assert len(calls) == 2
        path, headers = calls[-1]
        assert path == f"/api/companies/{C}/approvals?status=pending"
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert headers["User-Agent"].startswith("loopboard-connectors/") and "urllib" not in headers["User-Agent"]
    finally:
        srv.shutdown()


def test_http_getter_fails_at_once_on_4xx_without_the_key():
    srv, calls = _server([(401, {"error": f"bad key {KEY}"}, {})])
    try:
        get = paperclip.http_getter(f"http://127.0.0.1:{srv.server_port}", KEY, sleep=lambda s: None)
        with pytest.raises(SourceError) as ei:
            get(f"/api/companies/{C}/agents", {})
        assert len(calls) == 1 and "HTTP 401" in str(ei.value) and KEY not in str(ei.value)
    finally:
        srv.shutdown()


def test_redirect_is_refused():
    srv, calls = _server([(302, {}, {"Location": "/api/companies/x/issues"})])
    try:
        get = paperclip.http_getter(f"http://127.0.0.1:{srv.server_port}", KEY, sleep=lambda s: None)
        with pytest.raises(SourceError, match="redirect"):
            get(f"/api/companies/{C}/agents", {})
        assert len(calls) == 1  # the redirect target was never requested
    finally:
        srv.shutdown()


@pytest.mark.parametrize("url", ["http://paperclip.example.test", "ftp://x", "https://", "http://localhost.evil.test"])
def test_http_getter_needs_https(url):
    with pytest.raises(paperclip.ConfigError):
        paperclip.http_getter(url, KEY)
