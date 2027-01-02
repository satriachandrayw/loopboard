"""A small GitHub with real branches: commits have parents, a merge makes one, and compare is worked out from them. For
test_github_not_live.py and scripts/not-live-demo.py."""
import base64
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlsplit

from loopboard_connectors.github import GitHubHTTPError

DAY = 86400


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitHub:
    def __init__(self, repo="owner/shop", *, now, branches=("main", "development")):
        self.repo, self.now, self.n = repo, now, 0
        self.commits = {"root": {"parents": [], "at": now - 400 * DAY}}
        self.branches = dict.fromkeys(branches, "root")
        self.prs, self.brought, self.calls = {}, {}, []
        self.files = {}  # (branch, path) -> text
        self.running = set()  # numbers of pull requests whose checks still run

    def commit(self, branch, days, *parents):
        self.n += 1
        sha = f"c{self.n}"
        self.commits[sha] = {"parents": [self.branches[branch], *parents], "at": self.now - days * DAY}
        self.branches[branch] = sha
        return sha

    def reach(self, sha):
        seen, todo = set(), [sha]
        while todo:
            if (s := todo.pop()) not in seen:
                seen.add(s)
                todo += self.commits[s]["parents"]
        return seen

    def open(self, number, head, base, *, days, title=None, commits=1, draft=False, labels=()):
        if head not in self.branches:
            self.branches[head] = self.branches[base]
            for _ in range(commits):
                self.commit(head, days)
        self.prs[number] = {
            "number": number, "title": title or f"Change {number}", "body": "", "state": "open", "draft": draft, "merged_at": None,
            "merge_commit_sha": None, "user": {"login": "a"}, "created_at": iso(self.now - days * DAY), "updated_at": iso(self.now - days * DAY),
            "html_url": f"https://github.com/{self.repo}/pull/{number}", "labels": [{"name": x} for x in labels],
            "head": {"ref": head, "sha": self.branches[head], "repo": {"full_name": self.repo}},
            "base": {"ref": base, "repo": {"full_name": self.repo, "default_branch": "main"}}}
        return self

    def merge(self, number, *, days, squash=False, delete=False):
        pr = self.prs[number]
        head, base = pr["head"]["ref"], pr["base"]["ref"]
        self.brought[number] = self.reach(self.branches[head]) - self.reach(self.branches[base])
        sha = self.commit(base, days, *(() if squash else (self.branches[head],)))
        pr.update(state="closed", merged_at=iso(self.now - days * DAY), updated_at=iso(self.now - days * DAY), merge_commit_sha=sha)
        if delete:
            del self.branches[head]
        return self

    def __call__(self, url):
        self.calls.append(url)
        u = urlsplit(url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = unquote(u.path).removeprefix(f"/repos/{self.repo}")
        page, per = int(q.get("page", 1)), int(q.get("per_page", 30))
        cut = lambda rows: rows[(page - 1) * per:page * per]  # noqa: E731
        if m := re.fullmatch(r"/contents/(.+)", path):
            if (q["ref"], m[1]) not in self.files:
                raise GitHubHTTPError(404)
            return {"encoding": "base64", "content": base64.encodebytes(self.files[q["ref"], m[1]].encode()).decode()}
        if path == "/pulls":
            rows = [p for p in self.prs.values() if q["state"] in ("all", p["state"]) and q.get("base", p["base"]["ref"]) == p["base"]["ref"]
                    and q.get("head", "x:" + p["head"]["ref"]).split(":")[1] == p["head"]["ref"]]
            return cut(sorted(rows, key=lambda p: p["updated_at"], reverse=q.get("direction", "desc") == "desc"))
        if m := re.fullmatch(r"/compare/(.+)\.\.\.(.+)", path):
            if any(b not in self.branches for b in m.groups()):
                raise GitHubHTTPError(404)
            live, base = (self.reach(self.branches[b]) for b in m.groups())
            shas = sorted(base - live, key=lambda s: (self.commits[s]["at"], int(s[1:] or 0)))
            return {"commits": cut([self.told(s) for s in shas])}
        if m := re.fullmatch(r"/pulls/(\d+)(/\w+)?", path):
            n = int(m[1])
            if n not in self.prs:
                raise GitHubHTTPError(404)
            if m[2] is None:
                return self.prs[n]
            if m[2] == "/files":
                return [{"filename": f} for f in self.prs[n].get("files", ["src/app.py"])]
            if m[2] == "/commits":
                pr = self.prs[n]
                shas = self.brought.get(n) or self.reach(self.branches[pr["head"]["ref"]]) - self.reach(self.branches[pr["base"]["ref"]])
                return cut([self.told(s) for s in sorted(shas)])
            return []
        if path.endswith("/check-runs"):
            runs = [{"status": "queued"} for n in self.running if self.prs[n]["head"]["sha"] == path.split("/")[2]]
            return {"total_count": len(runs), "check_runs": runs}
        raise AssertionError(url)

    def told(self, sha):
        c = self.commits[sha]
        return {"sha": sha, "parents": [{"sha": p} for p in c["parents"]], "commit": {"committer": {"date": iso(c["at"])}}}
