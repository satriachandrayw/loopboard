"""Writes the GraphQL replay pages of tests/test_github_issues.py (neutral data, NOW = 1_800_000_000).

Run once from this directory: python3 make.py
"""
import json

NOW = "2027-01-15T08:00:00Z"
D1, D2, D3, D20 = "2027-01-14T08:00:00Z", "2027-01-13T08:00:00Z", "2027-01-12T08:00:00Z", "2026-12-26T08:00:00Z"
OLD = "2026-06-01T08:00:00Z"


def issue(n, title, *, state="OPEN", reason=None, updated=D1, closed=None, author="alice", labels=(),
          assignees=(), prs=()):
    return {"number": n, "title": title, "url": f"https://github.com/acme/app/issues/{n}", "state": state,
            "stateReason": reason, "updatedAt": updated, "closedAt": closed,
            "author": {"login": author} if author else None,
            "labels": {"nodes": [{"name": x} for x in labels]},
            "assignees": {"nodes": [{"login": x} for x in assignees]},
            "closedByPullRequestsReferences": {"nodes": [
                {"number": num, "repository": {"nameWithOwner": repo}} for repo, num in prs]}}


def page(nodes, cursor=None):
    return {"data": {"repository": {"issues": {
        "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}, "nodes": nodes}}}}


PAGES = {
    "open-1.json": page([
        issue(1, "Export fails", updated=OLD),
        issue(2, "Slow search", labels=["needs-triage", "bug"]),
        issue(3, "Upgrade the runtime", labels=["Blocked"]),
        issue(4, "Crash on save", author="builder-bot", labels=["needs-info"]),
        issue(5, "[DEMO-E2] Add export", labels=["ready-for-agent"], assignees=["builder-bot"]),
    ], cursor="c1"),
    "open-2.json": page([
        issue(6, "Retry uploads", labels=["ready-for-agent"]),
        issue(7, "Pick a pricing page", labels=["ready-for-human"]),
        issue(8, "Fix the footer", assignees=["alice", "builder-bot"]),
        issue(9, "Dark mode for print", labels=["wontfix"]),
        issue(10, "Typo on home", prs=[("Acme/App", 20)]),
        issue(11, "Shared header", prs=[("acme/site", 4)]),
    ]),
    "closed-1.json": page([
        issue(12, "Login loop", state="CLOSED", reason="COMPLETED", updated=D1, closed=D1, prs=[("acme/app", 21)]),
        issue(13, "Old idea", state="CLOSED", reason="NOT_PLANNED", updated=D2, closed=D2),
        issue(14, "Closed long ago", state="CLOSED", reason="COMPLETED", updated=D3, closed=D20),
        issue(15, "Outside the window", state="CLOSED", reason="COMPLETED", updated=D20, closed=D20),
    ], cursor="c2"),
}

if __name__ == "__main__":
    for name, body in PAGES.items():
        with open(name, "w") as f:
            json.dump(body, f, indent=1)
            f.write("\n")
