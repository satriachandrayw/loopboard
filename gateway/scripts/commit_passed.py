"""Whether the tests and the acceptance check passed on one commit, from GitHub's own record of the `ci` workflow.

    GITHUB_REPOSITORY=owner/name GITHUB_TOKEN=... python3 scripts/commit_passed.py <sha> [--push-only]

Exit 0 only when one run on exactly this commit has both jobs green. Runs of a pull request do not count: they test another
commit, and a fork may have changed what they run. Runs started by hand count for the gateway's deploy, which asks without
`--push-only`; ci.yml asks with it, to see whether a push to main can skip the tests."""
import json
import os
import sys
import urllib.request

NEEDED = {"test", "acceptance"}


def passed(sha: str, get, events=("push", "workflow_dispatch")) -> tuple[bool, str]:
    runs = [r for r in get(f"actions/workflows/ci.yml/runs?head_sha={sha}&per_page=50")["workflow_runs"]
            if r["head_sha"] == sha and r["event"] in events]
    if not runs:
        return False, "ci never ran on this commit; start it by hand on main and wait for it"
    for r in runs:
        jobs = {j["name"]: j["conclusion"] for j in get(f"actions/runs/{r['id']}/jobs?per_page=50")["jobs"]}
        if all(jobs.get(n) == "success" for n in NEEDED):
            return True, f"tests and acceptance passed in run {r['id']}"
    return False, "tests and acceptance have not both passed on this commit"


def _get(path: str) -> dict:
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    req = urllib.request.Request(f"{api}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}", headers={
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json", "User-Agent": "loopboard-deploy/1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


if __name__ == "__main__":
    ok, why = passed(sys.argv[1], _get, *([("push",)] if "--push-only" in sys.argv[2:] else []))
    print(why)
    sys.exit(not ok)
