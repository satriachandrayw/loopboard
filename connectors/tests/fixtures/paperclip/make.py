"""Writes the replay files of tests/test_paperclip.py (neutral data, NOW = 1_800_000_000).

Shapes follow the Paperclip server's own responses: activity rows are `activity_log` rows
(id, companyId, actorType, actorId, action, entityType, entityId, agentId, runId, responsibleUserId,
details, createdAt), approvals are `Approval` (payload redacted by the server), agents are agent rows.
`issue.created` details carry title, identifier, assigneeAgentId and status; `issue.updated` details
carry `changes: {field: {from, to}}`, or (recovery resolution) `status` with `_previous.status`.

Run once from this directory: python3 make.py
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
COMPANY = "00000000-0000-4000-8000-000000000001"
BUILDER = "00000000-0000-4000-8000-00000000a001"
REVIEWER = "00000000-0000-4000-8000-00000000a002"


def iid(n):
    return f"00000000-0000-4000-8000-0000000b{n:04d}"


def rid(n):
    return f"00000000-0000-4000-8000-0000000c{n:04d}"


def row(n, at, action, issue, details=None, actor=BUILDER, entity="issue"):
    return {"id": rid(n), "companyId": COMPANY, "actorType": "agent", "actorId": actor, "action": action,
            "entityType": entity, "entityId": iid(issue) if entity == "issue" else issue,
            "agentId": actor, "runId": None, "responsibleUserId": None, "details": details or {},
            "createdAt": at}


def created(n, at, issue, ident, title, status="todo", assignee=BUILDER):
    return row(n, at, "issue.created", issue, {
        "title": title, "identifier": ident, "assigneeAgentId": assignee, "assigneeUserId": None,
        "status": status, "statusDefaulted": False, "statusDefaultReason": "explicit"})


def updated(n, at, issue, ident, **changes):
    return row(n, at, "issue.updated", issue, {
        "identifier": ident, "authorizationReason": "assignee",
        "changes": {k: {"from": f, "to": t} for k, (f, t) in changes.items()},
        "_previous": {k: f for k, (f, _) in changes.items()}})


# Run 1: newest first, fewer than 500 rows (no gap).
RUN1 = [
    row(17, "2027-01-15T07:00:00.000Z", "issue.comment_added", 1,
        {"identifier": "OPS-1", "issueTitle": "Fix the login page (mobile)", "commentId": "c1",
         "bodySnippet": "comment text is never read"}),
    updated(16, "2027-01-15T06:00:00.000Z", 7, "OPS-7", priority=("low", "high")),
    row(15, "2027-01-15T05:30:00.000Z", "issue.updated", 8, {"identifier": "OPS-8", "status": "done",
                                                              "_previous": {"status": "in_progress"}}),
    row(14, "2027-01-15T05:00:00.000Z", "agent.updated", BUILDER, {"name": "builder"}, entity="agent"),
    row(13, "2027-01-15T04:00:00.000Z", "issue.updated", 4, {
        "identifier": "OPS-4", "status": "blocked", "source": "recovery_action_resolution",
        "recoveryActionId": "r1", "_previous": {"status": "todo"}}),
    row(12, "2027-01-15T03:30:00.000Z", "issue.updated", 2, {"identifier": "OPS-2", "status": "todo"}),
    updated(11, "2027-01-15T03:00:00.000Z", 2, "OPS-2", assigneeAgentId=(None, REVIEWER)),
    updated(10, "2027-01-14T09:00:00.000Z", 3, "OPS-3", status=("in_progress", "done")),
    updated(9, "2027-01-14T08:00:00.000Z", 1, "OPS-1", title=("Fix the login page", "Fix the login page (mobile)")),
    updated(8, "2027-01-13T11:00:00.000Z", 1, "OPS-1", status=("todo", "in_progress")),
    updated(7, "2027-01-13T10:30:00.000Z", 3, "OPS-3", status=("todo", "in_progress")),
    created(6, "2027-01-13T10:20:00.000Z", 4, "OPS-4", "Rotate the staging keys"),
    created(5, "2027-01-13T10:10:00.000Z", 3, "OPS-3", "Write the release notes"),
    created(4, "2027-01-13T10:05:00.000Z", 2, "OPS-2", "Triage the crash reports", status="backlog", assignee=None),
    created(3, "2027-01-13T10:00:00.000Z", 1, "OPS-1", "Fix the login page"),
    updated(2, "2026-12-26T08:00:00.000Z", 5, "OPS-5", status=("todo", "cancelled")),
    created(1, "2026-12-26T07:00:00.000Z", 5, "OPS-5", "An old idea"),
]

# Run 2: two new rows on top of the newest two rows of run 1 (already seen).
RUN2 = [
    updated(19, "2027-01-15T07:40:00.000Z", 6, "OPS-6", status=("todo", "blocked")),
    created(18, "2027-01-15T07:30:00.000Z", 6, "OPS-6", "Renew the domain"),
    updated(20, "2027-01-15T07:20:00.000Z", 1, "OPS-1", status=("in_progress", "in_review")),
    *RUN1[:2],
]

# Back-fill: the issue activity of an issue created before the first page (newest first).
ISSUE7 = [
    updated(16, "2027-01-15T06:00:00.000Z", 7, "OPS-7", priority=("low", "high")),
    updated(102, "2027-01-10T08:00:00.000Z", 7, "OPS-7", status=("todo", "in_review")),
    created(101, "2027-01-09T08:00:00.000Z", 7, "OPS-7", "Migrate the billing tables"),
]
# A routine execution issue: no issue.created row at all.
ISSUE8 = [
    row(15, "2027-01-15T05:30:00.000Z", "issue.updated", 8, {"identifier": "OPS-8", "status": "done",
                                                              "_previous": {"status": "in_progress"}}),
    row(104, "2027-01-15T05:00:00.000Z", "tool_gateway.discovery", 8, {"identifier": "OPS-8"}),
]


def approval(n, type_, payload, at):
    return {"id": f"a000000{n}-0000-4000-8000-00000000d00{n}", "companyId": COMPANY, "type": type_,
            "requestedByAgentId": BUILDER, "requestedByUserId": None, "status": "pending", "payload": payload,
            "decisionNote": None, "decidedByUserId": None, "decidedAt": None, "createdAt": at, "updatedAt": at}


APPROVALS1 = [
    approval(1, "request_board_approval", {"title": "Approve the launch budget", "summary": "never sent"},
             "2027-01-14T10:00:00.000Z"),
    approval(2, "hire_agent", {"name": "designer", "role": "designer"}, "2027-01-14T11:00:00.000Z"),
]
APPROVALS2 = APPROVALS1[1:]

AGENTS = [
    {"id": BUILDER, "companyId": COMPANY, "name": "builder", "role": "engineer", "title": None,
     "status": "idle", "adapterType": "process", "adapterConfig": {}, "runtimeConfig": {}},
    {"id": REVIEWER, "companyId": COMPANY, "name": "QA Reviewer", "role": "qa", "title": None,
     "status": "idle", "adapterType": "process", "adapterConfig": {}, "runtimeConfig": {}},
]


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n")


if __name__ == "__main__":
    for d, activity, approvals in ((HERE, RUN1, APPROVALS1), (HERE / "run2", RUN2, APPROVALS2)):
        write(d / "activity.json", activity)
        write(d / "approvals.json", approvals)
        write(d / "agents.json", AGENTS)
        write(d / f"issue-{iid(7)}.json", ISSUE7)
        write(d / f"issue-{iid(8)}.json", ISSUE8)
