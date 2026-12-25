"""GitHub issues as the ingest stage, source `github-issues` (read-only, GraphQL).

docs/design-lifecycle-connectors.md, Part 3. Status comes from the triage labels and the assignee; a
triaged issue asks for its own task and claims the watched PRs that close it, so an issue and its PR are
one task. The issue body is requested and sent only with `send_body` (docs/design-source-text.md): the
task's goal, description and done when come from it.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from . import routing
from .contract import Item, SourceError, clean_body, clean_labels, split_key_prefix
from .runs import Skips

SOURCE = "github-issues"
TITLE_MAX = 300
PER_PAGE = 100
MAX_PAGES = 20  # 2,000 open issues per repo, as the pulls listing
TRIAGE_LABELS = ("blocked", "needs-info", "ready-for-agent", "ready-for-human")

QUERY = """query($owner: String!, $name: String!, $states: [IssueState!], $order: IssueOrder, $after: String) {
  repository(owner: $owner, name: $name) {
    issues(first: %d, after: $after, states: $states, orderBy: $order) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number title url state stateReason updatedAt closedAt
        author { login }
        labels(first: 20) { nodes { name } }
        assignees(first: 5) { nodes { login } }
        closedByPullRequestsReferences(first: 10) { nodes { number repository { nameWithOwner } } }
      }
    }
  }
}""" % PER_PAGE
QUERY_WITH_BODY = QUERY.replace("updatedAt closedAt\n", "updatedAt closedAt body\n")

# Open issues oldest first (an issue updated mid-run keeps its place); closed ones newest update first,
# so paging stops at the lookback window.
OPEN = {"states": ["OPEN"], "order": {"field": "CREATED_AT", "direction": "ASC"}}
CLOSED = {"states": ["CLOSED"], "order": {"field": "UPDATED_AT", "direction": "DESC"}}


def _epoch(ts: str) -> float:
    return datetime.fromisoformat(ts).timestamp()


def _who(login: str | None, agent_logins: dict[str, str]) -> str | None:
    """agent:<name> for a configured agent login (GraphQL drops a bot's `[bot]` suffix), else human:<login>."""
    if not login:
        return None
    agent = agent_logins.get(login) or agent_logins.get(f"{login}[bot]")
    return f"agent:{agent}" if agent else f"human:{login}"


def _reporter_waiter(login: str | None, *, human: str, agent_logins: dict[str, str], needs_info: str) -> str:
    """Who a needs-info issue waits on. An outside reporter answers on the issue (`source:github`: a
    `human:` waiter would read as the owner). The owner's own report, an agent's report or an unknown
    reporter goes to the needs-info waiter: agents file issues under the owner's login, and the owner
    cannot owe himself more info, so a real question for him is asked as one, not implied by a label."""
    if login and login.lower() != human.lower() and (_who(login, agent_logins) or "").startswith("human:"):
        return "source:github"
    return needs_info


def map_issue(raw: dict, *, repo: str, project_key: str, human: str, agent_logins: dict[str, str],
              repos: dict[str, str], triage_waiting_on: str, needs_info_waiting_on: str | None = None,
              send_labels: bool = False, send_body: bool = False) -> Item:
    """One issue → one item. Status rows are checked in order; the first match wins.
    `triage_waiting_on` is the project's triage waiter; `needs_info_waiting_on` defaults to it."""
    labels = {(x.get("name") or "").lower() for x in (raw.get("labels") or {}).get("nodes") or []}
    assignees = [_who(a.get("login"), agent_logins) for a in (raw.get("assignees") or {}).get("nodes") or []]
    assignees = [a for a in assignees if a]
    agents = [a for a in assignees if a.startswith("agent:")]
    humans = [a for a in assignees if a.startswith("human:")]
    state, reason = raw["state"], raw.get("stateReason")
    blocked = None
    if state == "CLOSED" and reason == "COMPLETED":
        cat, waiting, rawst = "done", None, "closed:completed"
    elif state == "CLOSED" or "wontfix" in labels:
        cat, waiting = "canceled", None
        rawst = f"closed:{(reason or 'closed').lower()}" if state == "CLOSED" else "wontfix"
    elif "blocked" in labels:
        cat, waiting, blocked, rawst = "blocked", "source:github", "other", "blocked"
    elif "needs-info" in labels:
        author = _reporter_waiter((raw.get("author") or {}).get("login"), human=human, agent_logins=agent_logins,
                                  needs_info=needs_info_waiting_on or triage_waiting_on)
        cat, waiting, blocked, rawst = "blocked", author, "needs_input", "needs-info"
    elif "ready-for-agent" in labels:
        cat, waiting, rawst = "todo", agents[0] if agents else "source:github", "ready-for-agent"
    elif "ready-for-human" in labels:
        cat, waiting, rawst = "todo", humans[0] if humans else f"human:{human}", "ready-for-human"
    elif assignees:
        cat, waiting, rawst = "todo", assignees[0], "assigned"
    else:
        cat, waiting, rawst = "backlog", triage_waiting_on, "needs-triage"
    closing = (raw.get("closedByPullRequestsReferences") or {}).get("nodes") or []
    watched = {r.lower(): r for r in repos}
    claims: list[str] = []
    for pr in closing:
        name = watched.get(((pr.get("repository") or {}).get("nameWithOwner") or "").lower())
        ref = f"github:{name}#{pr['number']}" if name else None
        if ref and ref not in claims:
            claims.append(ref)
    triaged = bool(labels & set(TRIAGE_LABELS) or assignees or closing)
    url = raw.get("url") or None
    epic_key, task_key, title = split_key_prefix(raw.get("title") or "")
    return Item(source=SOURCE, external_id=f"{repo}#{raw['number']}", title=(title or f"#{raw['number']}")[:TITLE_MAX],
                url=url, status_category=cat, raw_status=rawst, owner=assignees[0] if assignees else None,
                waiting_on=waiting, blocked_reason=blocked, next_step=None, project_key=project_key,
                epic_key=epic_key, task_key=task_key, last_activity_at=raw["updatedAt"],
                own_task=True if triaged else None,
                task_description=f"Created from {url}" if triaged and url else None,
                claims=claims or None,
                labels=clean_labels(x.get("name") for x in (raw.get("labels") or {}).get("nodes") or [])
                if send_labels else None,
                body=clean_body(raw.get("body")) if send_body else None)


def _bad_nodes(errors) -> set[int]:
    """The issues of a page that GitHub says it could not read, by position. An error about anything else fails the
    run."""
    out = set()
    for e in errors or ():
        path = e.get("path") if isinstance(e, dict) else None
        if not isinstance(path, list) or path[:3] != ["repository", "issues", "nodes"] or len(path) < 4 \
                or not isinstance(path[3], int):
            raise SourceError("GitHub GraphQL error")
        out.add(path[3])
    return out


def _oldest(nodes) -> float:
    """When the page's last readable issue was updated: one that cannot be read never ends or extends the paging."""
    for raw in reversed(nodes):
        try:
            return _epoch(raw["updatedAt"])
        except (KeyError, TypeError, ValueError):
            continue
    return float("inf")


def _pages(graphql: Callable[[str, dict], Any], repo: str, kind: dict, cutoff: float | None, query: str = QUERY):
    """Yield issue nodes page by page; with a cutoff, stop after a page whose last issue is older."""
    owner, name = repo.split("/", 1)
    after = None
    for _ in range(MAX_PAGES):
        resp = graphql(query, {"owner": owner, "name": name, **kind, "after": after})
        if not isinstance(resp, dict):
            raise SourceError("GitHub GraphQL error")
        bad = _bad_nodes(resp.get("errors"))
        try:
            issues = resp["data"]["repository"]["issues"]
            nodes, info = issues["nodes"], issues["pageInfo"]
        except (KeyError, TypeError):
            raise SourceError("GitHub GraphQL error") from None
        if not isinstance(nodes, list):
            raise SourceError("unexpected GitHub response")
        for n, raw in enumerate(nodes):
            yield {"number": raw.get("number") if isinstance(raw, dict) else None, "unreadable": True} if n in bad else raw
        if not info.get("hasNextPage") or (cutoff is not None and _oldest(nodes) < cutoff):
            return
        after = info.get("endCursor")
    raise SourceError("too many issues to fetch")


def collect(graphql: Callable[[str, dict], Any], *, repos: dict[str, str], human: str,
            agent_logins: dict[str, str], lookback_days: int, triage_waiting_on: str, now: int,
            triage_by_project: dict[str, str] | None = None, needs_info_waiting_on: str | None = None,
            send_labels: bool = False, route: routing.Route = routing.identity,
            send_body: bool = False, skips: Skips | None = None) -> list[Item]:
    """Every open issue, plus issues closed within the lookback, of every watched repo. A project in
    `triage_by_project` has its own triage waiter (its triage runner); the rest use `triage_waiting_on`.
    `route` may move an issue to another project by its title and labels (routing rules). `send_body`
    reads and sends each issue's body. An issue that cannot be read is noted in `skips` and the others are
    returned."""
    skips = Skips() if skips is None else skips
    cutoff = now - lookback_days * 86400
    query = QUERY_WITH_BODY if send_body else QUERY
    items: list[Item] = []
    for repo, repo_project in repos.items():
        seen: set[int] = set()
        for kind, window in ((OPEN, None), (CLOSED, cutoff)):
            for raw in _pages(graphql, repo, kind, window, query):
                number = raw.get("number") if isinstance(raw, dict) else None
                if number is not None and number in seen:  # an issue that moved pages mid-run
                    continue
                try:
                    if raw.get("unreadable"):
                        raise SourceError("GitHub could not read it")
                    if raw["state"] == "CLOSED" and _epoch(raw.get("closedAt") or raw["updatedAt"]) < cutoff:
                        continue
                    labels = [x.get("name") for x in (raw.get("labels") or {}).get("nodes") or []]
                    project = route(repo_project, texts=[raw.get("title"), *labels])
                    triager = (triage_by_project or {}).get(project, triage_waiting_on)
                    items.append(map_issue(raw, repo=repo, project_key=project, human=human,
                                           agent_logins=agent_logins, repos=repos,
                                           triage_waiting_on=triager, needs_info_waiting_on=needs_info_waiting_on,
                                           send_labels=send_labels, send_body=send_body))
                    seen.add(number)
                except (SourceError, KeyError, TypeError, ValueError, AttributeError) as e:
                    skips.add(f"{repo}#{number if number is not None else '?'}", e)
    skips.require(len(items))
    return items
