"""GitHub pull request connector (read-only). Mapping rules: D19, D23, D23a, R10."""
from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from . import routing
from .client import USER_AGENT
from .contract import Item, SourceError, clean_labels, pr_body, split_key_prefix
from .runs import Skips

API = "https://api.github.com"
TITLE_MAX = 300
COMPARE_PER_PAGE = 250  # GitHub's maximum for the compare endpoint
NOT_CONTAINED_HTTP = {404, 422}  # e.g. a deleted base branch
FAILING = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
# A Kanban worktree branch names its card: the PR claims that card (and joins its task once filed).
CARD_BRANCH = re.compile(r"wt/(t_[0-9a-f]{8})")
# Filing hints (docs/design-auto-filing.md): "closes #12", "fixes owner/app#13", "resolved #14" in the PR
# body. The hints are the numbers only; the body itself is sent only with `send_body` (docs/design-source-text.md).
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+([\w.-]+/[\w.-]+)?#(\d{1,6})\b", re.I)
BRANCH_MAX = 200
CLOSES_MAX = 20


def closed_issues(body: str | None, repo: str) -> list[int] | None:
    """Issue numbers of this repo the body closes, in order of first mention (at most 20); None for none."""
    out: list[int] = []
    for other, n in CLOSES.findall(body or ""):
        if other and other.lower() != repo.lower():
            continue
        if int(n) >= 1 and int(n) not in out:
            out.append(int(n))
    return out[:CLOSES_MAX] or None


class GitHubHTTPError(SourceError):
    """GitHub answered with a non-2xx status."""

    def __init__(self, status: int):
        super().__init__(f"GitHub returned HTTP {status}")
        self.status = status


def _runs(checks) -> list[dict]:
    if isinstance(checks, dict):
        checks = checks.get("check_runs", [])
    return list(checks or [])


def _changes_requested(reviews) -> bool:
    latest: dict[str, tuple[str, str]] = {}
    for r in sorted(reviews or [], key=lambda r: r.get("submitted_at") or ""):
        state = r.get("state")
        if state in ("COMMENTED", "PENDING"):
            continue
        who = (r.get("user") or {}).get("login")
        latest[who] = (state, r.get("submitted_at") or "")
    return any(s == "CHANGES_REQUESTED" for s, _ in latest.values())


def map_pr(pr: dict, *, checks, reviews, project_key, human, agent_logins: dict[str, str],
           live_branches: list[str], filing_hints: bool = False, send_labels: bool = False,
           send_body: bool = False) -> Item:
    repo_number = f"{pr['number']}"
    login = (pr.get("user") or {}).get("login")
    agent = agent_logins.get(login)
    agent_tag = f"agent:{agent}" if agent else None
    human_tag = f"human:{human}"
    # A pull request nobody can merge yet is its author's to finish. With no agent known for the author, it waits on
    # GitHub, not on the owner: he has nothing to answer (loopboard#105).
    author = agent_tag or NOT_READY
    state = None
    merged_at = pr.get("merged_at")
    live_at = None
    if pr.get("state") == "closed" and merged_at:
        raw, cat, waiting = "merged", "review", human_tag
        if (pr.get("base") or {}).get("ref") in live_branches:
            live_at = merged_at
    elif pr.get("state") == "closed":
        raw, cat, waiting = "closed", "canceled", None
    elif pr.get("draft"):
        raw, cat, waiting, state = "draft", "in_progress", author, "draft"
    else:
        raw, cat = "open", "review"
        runs = _runs(checks)
        if any(r.get("status") == "completed" and r.get("conclusion") in FAILING for r in runs):
            waiting, state = author, "checks_failed"
        elif any(r.get("status") != "completed" for r in runs):
            waiting, state = "source:CI", "checks_running"
        elif _changes_requested(reviews):
            waiting, state = author, "changes_requested"
        else:
            waiting, state = human_tag, "unknown"  # _mark_mergeable reads the rest
    html = pr.get("html_url") or ""
    repo = pr.get("_repo") or _repo_from_url(html)
    epic_key, task_key, title = split_key_prefix(pr.get("title") or "")
    head = (pr.get("head") or {}).get("ref") or ""
    card = CARD_BRANCH.fullmatch(head)
    branch = closes = None
    if filing_hints:
        branch = head if 0 < len(head) <= BRANCH_MAX else None
        closes = closed_issues(pr.get("body"), repo)
    return Item(source="github", external_id=f"{repo}#{repo_number}",
                title=title[:TITLE_MAX], url=html or None,
                status_category=cat, raw_status=raw, owner=agent_tag, waiting_on=waiting,
                blocked_reason=None, next_step=None, project_key=project_key, epic_key=epic_key,
                task_key=task_key,
                last_activity_at=pr["updated_at"], merged_at=merged_at, live_at=live_at,
                merge_state=state, claims=[f"kanban:{card.group(1)}"] if card else None, branch=branch, closes=closes,
                labels=clean_labels(x.get("name") for x in pr.get("labels") or [] if isinstance(x, dict))
                if send_labels else None,
                body=pr_body(pr.get("body")) if send_body else None)


# --- MERGE STATE: can an open pull request be merged now (loopboard#105; docs/connectors.md, GitHub) ---
# The checks and reviews above leave two things unread: a conflict, and a check that reports as a commit status
# (Woodpecker, Jenkins). One GraphQL call per repo reads both, for its pull requests that pass everything else.
NOT_READY = "source:github"
MERGE_WAIT_SECONDS = 3
MERGE_FIELDS = "mergeable commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }"


def _merge_query(numbers: list[int]) -> str:
    prs = " ".join(f"p{n}: pullRequest(number: {n}) {{ {MERGE_FIELDS} }}" for n in numbers)
    return f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {prs} }} }}"


def _merge_state(pr: dict) -> str:
    rollup = (pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"] or {}).get("state")  # None: it has no checks
    if pr["mergeable"] == "CONFLICTING":
        return "conflict"
    if rollup in ("FAILURE", "ERROR"):
        return "checks_failed"
    if rollup in ("PENDING", "EXPECTED"):
        return "checks_running"
    return "ready" if pr["mergeable"] == "MERGEABLE" and rollup in (None, "SUCCESS") else "unknown"


def _read_merge_states(graphql, repo: str, numbers: list[int]) -> dict[int, str]:
    """The state of each pull request GitHub gave a whole answer for; one it did not is left out, never guessed."""
    owner, name = repo.split("/", 1)
    try:
        resp = graphql(_merge_query(numbers), {"owner": owner, "name": name})
        errors = resp.get("errors") or []
        if any(len(e.get("path") or []) < 2 for e in errors):  # not about one pull request
            return {}
        bad = {e["path"][1] for e in errors}
        found = resp["data"]["repository"]
    except GitHubHTTPError as e:
        if e.status in (401, 403, 429):
            raise
        return {}
    except GitHubUnreachable:
        raise
    except (SourceError, KeyError, TypeError, AttributeError):
        return {}
    out = {}
    for n in numbers:
        try:
            if f"p{n}" not in bad:
                out[n] = _merge_state(found[f"p{n}"])
        except (KeyError, TypeError, IndexError, AttributeError):
            continue
    return out


def _mark_mergeable(graphql, items: list[Item], *, listings: dict[str, list[dict]],
                    sleep: Callable[[float], None]) -> list[Item]:
    """Each open pull request still `unknown` gets its state, and its waiter when that is not `ready`. GitHub works out a
    conflict only when asked, so those it had no answer for are asked once more at the end."""
    at = {i.external_id: k for k, i in enumerate(items) if i.merge_state == "unknown"}
    left = {repo: ns for repo, prs in listings.items()
            if (ns := [pr["number"] for pr in prs if f"{repo}#{pr['number']}" in at])}
    for again in (False, True):
        if again and left:
            sleep(MERGE_WAIT_SECONDS)
        for repo, numbers in list(left.items()):
            for n, state in _read_merge_states(graphql, repo, numbers).items():
                if state == "unknown":
                    continue
                k = at[f"{repo}#{n}"]
                waits = items[k].waiting_on if state == "ready" else "source:CI" if state == "checks_running" \
                    else items[k].owner or NOT_READY
                items[k] = replace(items[k], merge_state=state, waiting_on=waits)
            left[repo] = [n for n in numbers if items[at[f"{repo}#{n}"]].merge_state == "unknown"]
            if not left[repo]:
                del left[repo]
    return items


# --- What a merged pull request changes (GitHub issue #46; docs/connectors.md, GitHub) ---
# Docs: anything under a top-level `docs/`, a Markdown file at the repo root, and a few named files at any depth.
# Tests: a file under a `tests/`, `test/`, `__tests__/`, `e2e/` or `__snapshots__/` folder, or named like a test.
# Anything else is code, so a pull request that touches any of it keeps today's rule. Other Markdown (a skill, a
# prompt, an agent's instructions, site content) is code: it ships. Files that steer agents (AGENTS_NAMES) are code
# in any folder, the repo root included (R1 a, 18 Dec 2026).
DOC_NAMES = {"readme.md", "changelog.md", "contributing.md", "license", "license.md"}
AGENTS_NAMES = {"agents.md", "claude.md"}
TEST_DIRS = {"tests", "test", "__tests__", "e2e", "__snapshots__"}
TEST_FILE = re.compile(r"(\.(test|spec)\.[A-Za-z0-9]+|\.snap)$|^test_.*\.py$|_test\.(py|go)$|^conftest\.py$")
FILES_MAX = 3000  # GitHub lists at most 3000 files of a pull request; at the cap the list may be cut, so unknown
FILES_PER_PAGE = 100


def path_kind(path: str) -> str:
    """`docs`, `tests` or `code` for one changed file."""
    parts = path.split("/")
    name = parts[-1]
    if name.lower() in AGENTS_NAMES:
        return "code"
    if parts[0] == "docs" and len(parts) > 1 or (len(parts) == 1 and name.lower().endswith((".md", ".mdx"))) \
            or name.lower() in DOC_NAMES:
        return "docs"
    if any(p in TEST_DIRS for p in parts[:-1]) or TEST_FILE.search(name):
        return "tests"
    return "code"


def change_scope(paths) -> str | None:
    """`docs`, `tests`, `docs_tests` or `code` for a pull request's changed files; None for an empty list."""
    kinds = {path_kind(p) for p in paths}
    if not kinds:
        return None
    if "code" in kinds:
        return "code"
    return "docs_tests" if kinds == {"docs", "tests"} else kinds.pop()


def _fetch_files(fetch_json, repo: str, number: int) -> list[str] | None:
    """The paths a pull request changes (a rename counts its old path too); None when GitHub cannot list them all
    (at its 3000-file cap) or answers 404/422: an unknown list keeps today's rule."""
    url = f"{API}/repos/{repo}/pulls/{number}/files?per_page={FILES_PER_PAGE}"
    paths: list[str] = []
    for page in range(1, FILES_MAX // FILES_PER_PAGE + 1):
        try:
            batch = fetch_json(f"{url}&page={page}")
        except GitHubHTTPError as e:
            if e.status in NOT_CONTAINED_HTTP:
                return None
            raise
        if not isinstance(batch, list):
            raise SourceError("unexpected GitHub response")
        for f in batch:
            paths += [f["filename"], *([f["previous_filename"]] if f.get("previous_filename") else [])]
        if len(batch) < FILES_PER_PAGE:
            return paths
    return None


def _mark_scope(fetch_json, items: list[Item], listings: dict[str, list[dict]], cache: dict,
                skips: Skips) -> list[Item]:
    """Each merged pull request that is not live yet gets its `change_scope`, from its file list: one call per
    page of 100 files, once per merge commit (`cache`, `<repo>#<n>` -> {sha, scope}, updated in place; entries no
    longer needed are dropped). A live one needs none: it is done already."""
    prs = {f"{repo}#{pr['number']}": pr for repo, listing in listings.items() for pr in listing}
    keep = {}
    for k, item in enumerate(items):
        pr = prs.get(item.external_id)
        if pr is None or not item.merged_at or item.live_at or not pr.get("merge_commit_sha"):
            continue
        sha, hit = pr["merge_commit_sha"], cache.get(item.external_id)
        if hit and hit.get("sha") == sha:
            scope = hit.get("scope")
        else:
            try:
                paths = _fetch_files(fetch_json, item.external_id.rsplit("#", 1)[0], pr["number"])
            except (SourceError, KeyError, TypeError, ValueError, AttributeError) as e:
                _skip_pr(skips, item.external_id, e)  # sent without its scope, which the next run reads again
                continue
            scope = None if paths is None else change_scope(paths)
        keep[item.external_id] = {"sha": sha, "scope": scope}
        if scope is not None:
            items[k] = replace(item, change_scope=scope)
    cache.clear()
    cache.update(keep)
    return items


def _repo_from_url(html: str) -> str:
    parts = html.split("github.com/", 1)[-1].split("/")
    return "/".join(parts[:2])


def _epoch(ts: str) -> float:
    return datetime.fromisoformat(ts).timestamp()


def collect(fetch_json: Callable[[str], Any], *, repos: dict[str, str], human, agent_logins: dict[str, str],
            live_branches: dict[str, list[str]], lookback_days: int, now: int,
            filing_hints: bool = False, send_labels: bool = False,
            route: routing.Route = routing.identity, scope_cache: dict | None = None,
            send_body: bool = False, skips: Skips | None = None,
            graphql: Callable[[str, dict], Any] | None = None, sleep: Callable[[float], None] = time.sleep,
            held: set[str] | None = None, development: dict[str, list[str]] | None = None) -> list[Item]:
    """`graphql` reads which open PRs can be merged (_mark_mergeable); without it those are sent as `unknown`.
    `route` may move a PR to another project by its title, head branch and labels (routing rules). With
    `scope_cache` (a dict, kept between runs by the caller), a merged PR not live yet gets its `change_scope`.
    `send_body` sends each PR's body, and also every open PR older than the window: its task is still open, and
    would otherwise never get its text. `held` (what the board still holds as open or waiting; None: off) adds what is not
    live yet, however old (not_live.py); `development` names a repo's development branches. A PR that cannot be read is noted in `skips` and the others are returned;
    a repo that cannot be listed, a refused login or a rate limit fails the run."""
    skips = Skips() if skips is None else skips
    cutoff = now - lookback_days * 86400
    items: list[Item] = []
    listings: dict[str, list[dict]] = {}
    from . import not_live  # it builds on this module
    read: list[not_live.Repo] = []
    for repo, project in repos.items():
        prs = _fetch_pulls(fetch_json, repo, cutoff, skips)
        if send_body or held is not None:
            seen = {pr["number"] for pr in prs}
            prs += [pr for pr in _fetch_idle_open(fetch_json, repo, cutoff, skips) if pr["number"] not in seen]
        older: set[int] = set()
        if held is not None:
            try:
                r = not_live.read_repo(fetch_json, repo, prs, project=project, live=live_branches.get(repo, []),
                                       dev=(development or {}).get(repo), held=held, cutoff=cutoff, skips=skips)
            except (KeyError, TypeError, ValueError, AttributeError):
                raise SourceError("unexpected GitHub response") from None
            read.append(r)
            prs, older = list(r.prs.values()), r.older
        listings[repo] = prs
        for pr in prs:
            try:
                if _epoch(pr["updated_at"]) < cutoff and pr["number"] not in older \
                        and not ((send_body or held is not None) and pr.get("state") == "open"):
                    continue
                checks = reviews = []
                if pr.get("state") == "open" and not pr.get("draft"):
                    checks = _fetch_check_runs(
                        fetch_json, f"{API}/repos/{repo}/commits/{pr['head']['sha']}/check-runs?per_page=100")
                    reviews = _fetch_reviews(
                        fetch_json, f"{API}/repos/{repo}/pulls/{pr['number']}/reviews?per_page=100")
                pr = dict(pr, _repo=repo)
                labels = [x.get("name") for x in pr.get("labels") or [] if isinstance(x, dict)]
                key = route(project, texts=[pr.get("title"), (pr.get("head") or {}).get("ref"), *labels])
                items.append(map_pr(pr, checks=checks, reviews=reviews, project_key=key, human=human,
                                    agent_logins=agent_logins, live_branches=live_branches.get(repo, []),
                                    filing_hints=filing_hints, send_labels=send_labels, send_body=send_body))
            except (SourceError, KeyError, TypeError, ValueError, AttributeError) as e:
                _skip_pr(skips, f"{repo}#{pr['number']}", e)
    skips.require(len(items))
    if graphql is not None:
        items = _mark_mergeable(graphql, items, listings=listings, sleep=sleep)
    try:
        if held is not None:
            items = not_live.mark(fetch_json, items, read, cutoff=cutoff, now=now, skips=skips)
        else:
            items = _mark_released(fetch_json, items, listings, live_branches=live_branches, cutoff=cutoff, now=now,
                                   skips=skips)
        return items if scope_cache is None else _mark_scope(fetch_json, items, listings, scope_cache, skips)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise SourceError("unexpected GitHub response") from None


def _skip_pr(skips: Skips, pr_id: str, e: Exception) -> None:
    """Leave one PR out. A refused login, a rate limit or a dropped connection is GitHub's, not the PR's, so it fails
    the run; so do more failures than one bad PR explains."""
    if isinstance(e, GitHubHTTPError) and e.status in (401, 403, 429) or isinstance(e, GitHubUnreachable):
        raise e
    if isinstance(e, SourceError):
        skips.failed_read(pr_id, e)
    else:
        skips.add(pr_id, e)


def _mark_released(fetch_json, items: list[Item], listings: dict[str, list[dict]], *,
                   live_branches: dict[str, list[str]], cutoff: int, now: int, skips: Skips) -> list[Item]:
    """D23a: a merged PR whose base B is not live becomes live once a live branch L contains its merge commit.

    One branch compare per (repo, B, L) lists the commits B has and L lacks; a PR is live in L iff its
    merge_commit_sha is not among them.
    """
    by_id = {i.external_id: k for k, i in enumerate(items)}
    for repo, prs in listings.items():
        live = live_branches.get(repo, [])
        if not live:
            continue
        releases: dict[str, list[tuple[float, str]]] = {b: [] for b in live}  # L -> (merged_at epoch, iso)
        candidates: dict[str, list[tuple[float, dict]]] = {}  # B -> [(merged_at epoch, pr)]
        for pr in prs:
            merged_at = pr.get("merged_at")
            if pr.get("state") != "closed" or not merged_at:
                continue
            try:
                merged = _epoch(merged_at)
                base = (pr.get("base") or {}).get("ref")
                if base in live:
                    releases[base].append((merged, merged_at))
                elif pr.get("merge_commit_sha") and f"{repo}#{pr['number']}" in by_id and merged >= cutoff:
                    candidates.setdefault(base, []).append((merged, pr))
            except (KeyError, TypeError, ValueError, AttributeError) as e:
                skips.add(f"{repo}#{pr['number']}", e)
        for base, merged_prs in candidates.items():
            live_at: dict[int, str] = {}
            for branch in live:
                missing = _missing_from(fetch_json, repo, branch, base)
                if missing is None:  # 404/422: nothing into this base counts as live in this branch
                    continue
                rel = sorted(releases[branch])
                for merged, pr in merged_prs:
                    if pr["merge_commit_sha"] in missing:
                        continue
                    later = [iso for t, iso in rel if t >= merged]
                    at = later[0] if later else _iso(now)
                    if pr["number"] not in live_at or _epoch(at) < _epoch(live_at[pr["number"]]):
                        live_at[pr["number"]] = at
            for number, at in live_at.items():
                k = by_id[f"{repo}#{number}"]
                items[k] = replace(items[k], live_at=at)
    return items


def _missing_from(fetch_json, repo: str, live: str, base: str) -> dict[str, dict] | None:
    """The commits on `base` that `live` lacks, by SHA, or None if GitHub cannot compare the branches."""
    q = urllib.parse.quote
    url = f"{API}/repos/{repo}/compare/{q(live, safe='/')}...{q(base, safe='/')}?per_page={COMPARE_PER_PAGE}"
    found: dict[str, dict] = {}
    for page in range(1, MAX_PAGES + 1):
        try:
            data = fetch_json(f"{url}&page={page}")
        except GitHubHTTPError as e:
            if e.status in NOT_CONTAINED_HTTP:
                return None
            raise
        commits = data.get("commits") if isinstance(data, dict) else None
        if not isinstance(commits, list):
            raise SourceError("unexpected GitHub response")
        found.update((c["sha"], c) for c in commits)
        if len(commits) < COMPARE_PER_PAGE:
            return found
    raise SourceError("too many commits to compare")


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


MAX_PAGES = 20
PER_PAGE = 100


def _readable(batch: list, repo: str, skips: Skips) -> list[dict]:
    """The page's PRs that can be named and dated; the others are skipped."""
    out = []
    for pr in batch:
        number = pr.get("number") if isinstance(pr, dict) else None
        try:
            hash(pr["number"]), _epoch(pr["updated_at"])
            out.append(pr)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            skips.add(f"{repo}#{number if number is not None else '?'}", e)
    return out


def _fetch_pulls(fetch_json, repo: str, cutoff: float, skips: Skips) -> list[dict]:
    """Pages the pulls listing (updated desc) until a page is empty or short, or ends before the cutoff."""
    url = f"{API}/repos/{repo}/pulls?state=all&sort=updated&direction=desc&per_page={PER_PAGE}"
    prs: list[dict] = []
    seen: set = set()
    for page in range(1, MAX_PAGES + 1):
        batch = fetch_json(f"{url}&page={page}")
        if not isinstance(batch, list):
            raise SourceError("unexpected GitHub response")
        good = _readable(batch, repo, skips)
        for pr in good:
            if pr["number"] not in seen:  # a PR updated mid-run can move onto a later page
                seen.add(pr["number"])
                prs.append(pr)
        if len(batch) < PER_PAGE or (good and _epoch(good[-1]["updated_at"]) < cutoff):
            return prs
    raise SourceError("too many pull requests to fetch")


def _fetch_idle_open(fetch_json, repo: str, cutoff: float, skips: Skips) -> list[dict]:
    """The open pull requests last updated before the cutoff, oldest first: one call, unless over 100 are idle."""
    url = f"{API}/repos/{repo}/pulls?state=open&sort=updated&direction=asc&per_page={PER_PAGE}"
    prs: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        batch = fetch_json(f"{url}&page={page}")
        if not isinstance(batch, list):
            raise SourceError("unexpected GitHub response")
        good = _readable(batch, repo, skips)
        idle = [pr for pr in good if _epoch(pr["updated_at"]) < cutoff]
        prs += idle
        if len(batch) < PER_PAGE or len(idle) < len(good):
            return prs
    raise SourceError("too many pull requests to fetch")


def _fetch_check_runs(fetch_json, url: str) -> dict:
    runs: list = []
    total = None
    for page in range(1, MAX_PAGES + 1):
        data = fetch_json(url if page == 1 else f"{url}&page={page}")
        if not isinstance(data, dict):
            raise SourceError("unexpected GitHub response")
        batch = data.get("check_runs") or []
        total = data.get("total_count", len(batch)) if total is None else total
        runs += batch
        if not batch or len(runs) >= total:
            return {"total_count": total, "check_runs": runs}
    raise SourceError("too many check runs to fetch")


def _fetch_reviews(fetch_json, url: str) -> list:
    reviews: list = []
    for page in range(1, MAX_PAGES + 1):
        batch = fetch_json(url if page == 1 else f"{url}&page={page}")
        if not isinstance(batch, list):
            raise SourceError("unexpected GitHub response")
        reviews += batch
        if len(batch) < PER_PAGE:
            return reviews
    raise SourceError("too many reviews to fetch")


class _SameHostRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_prefix: str):
        self.allowed_prefix = allowed_prefix

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(self.allowed_prefix):
            raise SourceError("GitHub redirected to an unexpected host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


FETCH_ATTEMPTS = 3  # GETs are idempotent; a dropped connection or a GitHub 5xx is retried


GRAPHQL_URL = API + "/graphql"


def default_fetch_json(token: str, *, allowed_prefix: str = API + "/",
                       sleep: Callable[[float], None] = time.sleep) -> Callable[[str], Any]:
    request = _requester(token, allowed_prefix=allowed_prefix, sleep=sleep)
    return lambda url: request(url, None)


def default_graphql(token: str, *, url: str = GRAPHQL_URL, allowed_prefix: str = API + "/",
                    sleep: Callable[[float], None] = time.sleep) -> Callable[[str, dict], Any]:
    """A read-only GraphQL query as a POST, with the GETs' User-Agent, retries and redirect rule."""
    request = _requester(token, allowed_prefix=allowed_prefix, sleep=sleep)
    return lambda query, variables: request(url, json.dumps({"query": query, "variables": variables}).encode())


def _requester(token: str, *, allowed_prefix: str,
               sleep: Callable[[float], None]) -> Callable[[str, bytes | None], Any]:
    opener = urllib.request.build_opener(_SameHostRedirects(allowed_prefix))

    def fetch_once(url: str, body: bytes | None) -> Any:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": USER_AGENT}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=body, headers=headers, method="GET" if body is None else "POST")
        try:
            with opener.open(req, timeout=30) as resp:
                if resp.status != 200:
                    raise GitHubHTTPError(resp.status)
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise GitHubHTTPError(e.code) from None
        # http.client.HTTPException covers IncompleteRead (connection dropped mid-body),
        # which is not an OSError and used to escape as a raw traceback.
        except (urllib.error.URLError, OSError, http.client.HTTPException):
            raise _TransientFetchError("GitHub request failed") from None
        except ValueError:
            raise SourceError("GitHub returned invalid JSON") from None

    def fetch(url: str, body: bytes | None) -> Any:
        # A GraphQL query is a read, so retrying its POST is as safe as retrying a GET.
        for attempt in range(1, FETCH_ATTEMPTS + 1):
            try:
                return fetch_once(url, body)
            except _TransientFetchError:
                if attempt == FETCH_ATTEMPTS:
                    raise GitHubUnreachable("GitHub request failed") from None
            except GitHubHTTPError as e:
                if e.status < 500 or attempt == FETCH_ATTEMPTS:
                    raise
            sleep(2 ** (attempt - 1))
    return fetch


class _TransientFetchError(Exception):
    pass


class GitHubUnreachable(SourceError):
    """No answer after every attempt."""
