"""What is not on the live branch yet, whatever its age (GitHub issue #119; docs/connectors.md, "Not live yet").

With `[github] not_live = true` each pull request also says how it stands to its repo's release: `release`, a dict of
`project` (the repo's own project), `base`, `opened_at`, and when they apply `state`, `role` and `pull`:

- `state` of a merged one: `waiting` (on a development branch, not on a live one), `live`, `carried` (merged into another
  pull request's branch, and goes where that one goes) or `elsewhere` (merged into a branch nothing carries on).
- `role`: `release` (an open one that brings development to a live branch) or `back_merge` (it only brings a live branch
  back into development).
- `pull`: the number of the open release pull request a waiting one is in.

Nothing is kept between runs. GitHub says which commits development has and live lacks; the board says which pull requests
it still holds as open or waiting (`held`), so one that left the window is read again until it is live."""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field, replace

from . import github
from .contract import Item, SourceError
from .github import API, MAX_PAGES, PER_PAGE, GitHubHTTPError
from .runs import Skips

DEVELOPMENT = ["development"]
DAY = 86400
PARENTS_MAX = 5  # a branch merged into a branch merged into a branch


@dataclass
class Repo:
    """What one run read of one repo beyond its listing."""
    name: str
    project: str
    live: list[str]
    dev: list[str]
    prs: dict[int, dict]
    ahead: dict[str, dict] = field(default_factory=dict)  # development branch -> {sha: commit} no live branch has
    older: set[int] = field(default_factory=set)  # read though they are outside the window
    compared: dict[str, dict | None] = field(default_factory=dict)
    into_live: list[dict] | None = None

    @property
    def missing(self) -> dict[str, dict]:
        return {sha: c for commits in self.ahead.values() for sha, c in commits.items()}


def _base(pr) -> str | None:
    return (pr.get("base") or {}).get("ref")


def _head(pr) -> str | None:
    """The head branch when it is one of this repo; a fork's branch of the same name is another branch."""
    head = pr.get("head") or {}
    theirs, ours = (((x or {}).get("repo") or {}).get("full_name") for x in (head, pr.get("base")))
    return None if theirs and ours and theirs != ours else head.get("ref")


def read_repo(fetch_json, name: str, prs: list[dict], *, project: str, live: list[str], dev: list[str] | None, held: set[str],
              cutoff: float, skips: Skips) -> Repo:
    """The repo's listing with every older pull request that counts: what waits on a development branch, and what the board
    still holds as open or waiting (`held`)."""
    default = next((d for pr in prs if (d := ((pr.get("base") or {}).get("repo") or {}).get("default_branch"))), None)
    names = dev if dev is not None else [*DEVELOPMENT, *([default] if default else [])]
    r = Repo(name, project, live, [b for b in dict.fromkeys(names) if b not in live], {pr["number"]: pr for pr in prs})
    if live:
        for b in r.dev:
            if (commits := _ahead(fetch_json, r, b)) is not None:
                r.ahead[b] = commits
    for b, commits in r.ahead.items():
        since = min((t for c in commits.values() if (t := _committed(c)) is not None), default=cutoff)
        if since >= cutoff:
            continue
        for pr in _closed_into(fetch_json, name, b, since - DAY, skips):
            if pr.get("merged_at") and pr.get("merge_commit_sha") in commits and pr["number"] not in r.prs:
                _add(r, pr)
    r.older |= {n for n, pr in r.prs.items() if pr.get("merged_at") and pr.get("merge_commit_sha") in r.missing or f"{name}#{n}" in held}
    for ref in sorted(held):
        repo, _, n = ref.rpartition("#")
        if repo == name and n.isdigit() and int(n) not in r.prs:
            try:
                _add(r, _checked(fetch_json(f"{API}/repos/{name}/pulls/{n}")))
            except (SourceError, KeyError, TypeError, ValueError, AttributeError) as e:
                github._skip_pr(skips, ref, e)
    return r


def _add(r: Repo, pr: dict) -> None:
    r.prs[pr["number"]] = pr
    r.older.add(pr["number"])


def _checked(pr) -> dict:
    github._epoch(pr["updated_at"]), pr["number"]
    return pr


def _committed(commit: dict) -> float | None:
    at = ((commit.get("commit") or {}).get("committer") or {}).get("date")
    return github._epoch(at) if at else None


def _ahead(fetch_json, r: Repo, base: str) -> dict[str, dict] | None:
    """The commits `base` has and no live branch has; None when GitHub can compare it with none of them."""
    if base not in r.compared:
        found = [c for b in r.live if (c := github._missing_from(fetch_json, r.name, b, base)) is not None]
        r.compared[base] = {s: c for s, c in found[0].items() if all(s in f for f in found)} if found else None
    return r.compared[base]


def _closed_into(fetch_json, repo: str, base: str, since: float, skips: Skips) -> list[dict]:
    """The closed pull requests into `base` updated since then: a merge is an update, so none merged since is missing."""
    url = f"{API}/repos/{repo}/pulls?state=closed&base={urllib.parse.quote(base, safe='')}&sort=updated&direction=desc&per_page={PER_PAGE}"
    out: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        batch = fetch_json(f"{url}&page={page}")
        if not isinstance(batch, list):
            raise SourceError("unexpected GitHub response")
        good = github._readable(batch, repo, skips)
        out += good
        if len(batch) < PER_PAGE or good and github._epoch(good[-1]["updated_at"]) < since:
            return out
    raise SourceError("too many pull requests to fetch")


def mark(fetch_json, items: list[Item], repos: list[Repo], *, cutoff: float, now: int, skips: Skips) -> list[Item]:
    """Each pull request with its `release`, and `live_at` when it is live through a release (in place of D23a's check)."""
    at = {i.external_id: k for k, i in enumerate(items)}
    for r in repos:
        waiting: list[dict] = []
        for n, pr in list(r.prs.items()):
            if (k := at.get(f"{r.name}#{n}")) is None:
                continue
            state = live_at = None
            if pr.get("merged_at"):
                try:
                    state, live_at = _state(fetch_json, r, pr, cutoff=cutoff, now=now, skips=skips)
                except (KeyError, TypeError, ValueError, AttributeError) as e:
                    skips.add(f"{r.name}#{n}", e)
                    continue
                if state == "waiting":
                    waiting.append(pr)
            role = "back_merge" if _back(r, pr, state) else None
            facts = {"project": r.project, "base": _base(pr), "opened_at": pr.get("created_at"), "state": state, "role": role}
            items[k] = replace(items[k], live_at=live_at or items[k].live_at, release={a: b for a, b in facts.items() if b})
        _mark_in_release(fetch_json, items, at, r, waiting)
    return items


def _state(fetch_json, r: Repo, pr: dict, *, cutoff: float, now: int, skips: Skips, depth: int = 0) -> tuple[str | None, str | None]:
    """Where a merged pull request is now, and since when it is live."""
    base, sha, merged = _base(pr), pr.get("merge_commit_sha"), github._epoch(pr["merged_at"])
    if base in r.live:
        return "live", pr["merged_at"]
    if not sha or not r.live:
        return None, None
    if sha in r.missing:
        return "waiting", None
    if base in r.ahead:
        return "live", _live_since(fetch_json, r, merged, cutoff=cutoff, now=now, skips=skips)
    # Not on development by its own commit: it went into the branch of another pull request, or development is gone.
    parents = [p for p in r.prs.values() if _head(p) == base and p["number"] != pr["number"]]
    if not parents:
        owner = r.name.split("/", 1)[0]
        parents = github._readable(fetch_json(f"{API}/repos/{r.name}/pulls?state=all&per_page={PER_PAGE}"
                                              f"&head={urllib.parse.quote(f'{owner}:{base}', safe='')}"), r.name, skips)
    later = sorted((p for p in parents if p.get("merged_at") and github._epoch(p["merged_at"]) >= merged),
                   key=lambda p: github._epoch(p["merged_at"]))
    if later and depth < PARENTS_MAX:
        state, live_at = _state(fetch_json, r, later[0], cutoff=cutoff, now=now, skips=skips, depth=depth + 1)
        return ("carried" if state == "waiting" else state), live_at
    if any(p.get("state") == "open" for p in parents):
        return "carried", None
    ahead = _ahead(fetch_json, r, base)
    if ahead is not None and sha not in ahead:
        return "live", _live_since(fetch_json, r, merged, cutoff=cutoff, now=now, skips=skips)
    return "elsewhere", None


def _live_since(fetch_json, r: Repo, merged: float, *, cutoff: float, now: int, skips: Skips) -> str:
    """The merge of the first pull request into a live branch after it, else now. One merged before the window may have
    been released before it too, so those releases are read once."""
    if merged < cutoff and r.into_live is None:
        r.into_live = [pr for b in r.live for pr in _closed_into(fetch_json, r.name, b, merged, skips)]
    times = [(github._epoch(m), m) for pr in (*r.prs.values(), *(r.into_live or ()))
             if (m := pr.get("merged_at")) and _base(pr) in r.live]
    return min((t for t in times if t[0] >= merged), default=(now, github._iso(now)))[1]


def _back(r: Repo, pr: dict, state: str | None) -> bool:
    """Whether it only brings a live branch back into development. A merged one from a branch of another name counts too when
    every commit it brought is a merge or is live already."""
    if _base(pr) in r.live:
        return False
    if _head(pr) in r.live:
        return True
    missing = r.missing if state == "waiting" else {}
    parents = [p.get("sha") for p in missing.get(pr.get("merge_commit_sha"), {}).get("parents") or ()]
    if len(parents) < 2:  # a squash or a rebase: its commits say nothing about where they came from
        return False
    before, brought = _reach(missing, parents[:1]), _reach(missing, parents[1:])
    return all(len(missing[s].get("parents") or ()) > 1 for s in brought - before)


def _reach(commits: dict[str, dict], start) -> set[str]:
    seen, todo = set(), [s for s in start if s in commits]
    while todo:
        if (s := todo.pop()) not in seen:
            seen.add(s)
            todo += [p["sha"] for p in commits[s].get("parents") or () if p.get("sha") in commits]
    return seen


def _mark_in_release(fetch_json, items: list[Item], at: dict[str, int], r: Repo, waiting: list[dict]) -> None:
    """The open pull requests that bring development to a live branch, and what waits in each. One from a branch cut for the
    release holds what its own commits hold."""
    def set_(n: int, **facts) -> None:
        k = at[f"{r.name}#{n}"]
        items[k] = replace(items[k], release={**items[k].release, **facts})

    for n, pr in sorted(r.prs.items()):
        if pr.get("state") != "open" or _base(pr) not in r.live or f"{r.name}#{n}" not in at or items[at[f"{r.name}#{n}"]].release is None:
            continue
        if (head := _head(pr)) in r.dev:
            shas = set(r.ahead.get(head) or ())
        elif waiting:
            shas = _commits_of(fetch_json, r.name, n)
        else:
            continue
        inside = [w for w in waiting if w["merge_commit_sha"] in shas]
        if inside or head in r.dev:
            set_(n, role="release")
        for w in inside:
            set_(w["number"], pull=n)


def _commits_of(fetch_json, repo: str, number: int) -> set[str]:
    """GitHub lists at most 250 commits of a pull request."""
    out: set[str] = set()
    for page in (1, 2, 3):
        try:
            batch = fetch_json(f"{API}/repos/{repo}/pulls/{number}/commits?per_page={PER_PAGE}&page={page}")
        except GitHubHTTPError as e:
            if e.status in github.NOT_CONTAINED_HTTP:
                return out
            raise
        if not isinstance(batch, list):
            raise SourceError("unexpected GitHub response")
        out |= {c["sha"] for c in batch}
        if len(batch) < PER_PAGE:
            break
    return out
