"""When a push to main skips the tests, and when it deploys. The conditions and the small scripts are read from ci.yml itself:
what runs here is what GitHub runs, except that GitHub's record is a small stand-in on this machine."""
import itertools
import json
import os
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml

from tests.test_deploy import FLOWS, ROOT, runs

CI = yaml.safe_load((FLOWS / "ci.yml").read_text())
JOBS = CI["jobs"]
RESULTS = ("success", "failure", "cancelled", "skipped")
MAIN = {"github.event_name": "push", "github.ref": "refs/heads/main"}
STATUS = re.compile(r"\b(success|failure|cancelled|always)\(\)")


def holds(job: str, needs: dict, *, passed="", cancelled=False, github=MAIN) -> bool:
    """A job's `if`, worked out as GitHub does. `needs` has the results, `passed` the answer of `earlier`."""
    text = JOBS[job]["if"].strip().removeprefix("${{").removesuffix("}}")
    if not STATUS.search(text):
        text = f"success() && ({text})"
    values = {**github, **{f"needs.{n}.result": r for n, r in needs.items()}, "needs.earlier.outputs.passed": passed}
    calls = {"always()": True, "cancelled()": cancelled, "success()": not cancelled and all(r == "success" for r in needs.values())}
    out = []
    for token in re.findall(r"'[^']*'|&&|\|\||==|!=|!|\(\)|[()]|[\w.-]+(?:\(\))?|\S", text):
        plain = {"&&": "and", "||": "or", "!": "not", "==": "==", "!=": "!=", "(": "(", ")": ")"}.get(token)
        out.append(plain or repr(token[1:-1] if token[0] == "'" else calls[token] if token in calls else values[token]))
    return bool(eval(" ".join(out)))  # noqa: S307 - the text is our own workflow


def script(job: str, name: str) -> str:
    return next(s["run"] for s in JOBS[job]["steps"] if s.get("name") == name)


# --- the lookup: does this commit skip the tests? ---

GREEN = {"test": "success", "acceptance": "success"}


@pytest.fixture
def look(tmp_path):
    """Runs the step of ci.yml with the real commit_passed.py against a stand-in for GitHub; gives what it told the other jobs."""
    servers = []

    def _look(rows):
        answer = runs(*rows) if rows is not None else None

        class GitHub(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if answer else 502)
                self.end_headers()
                if answer:
                    self.wfile.write(json.dumps(answer(self.path.removeprefix("/repos/o/r/"))).encode())

            def log_message(self, *_):
                pass

        servers.append(HTTPServer(("127.0.0.1", 0), GitHub))
        threading.Thread(target=servers[-1].serve_forever, daemon=True).start()
        out = tmp_path / "output"
        out.write_text("")
        r = subprocess.run(["bash", "-e", "-c", script("earlier", "look it up")], cwd=ROOT, capture_output=True, text=True, env={
            "PATH": os.environ["PATH"], "GITHUB_API_URL": f"http://127.0.0.1:{servers[-1].server_port}", "GITHUB_REPOSITORY": "o/r",
            "GITHUB_TOKEN": "t-secret", "GITHUB_SHA": "a", "GITHUB_OUTPUT": str(out), "no_proxy": "*"})
        assert r.returncode == 0, r.stderr
        assert "t-secret" not in r.stdout + r.stderr
        return out.read_text().strip()
    yield _look
    for s in servers:
        s.shutdown()
        s.server_close()


@pytest.mark.parametrize(("rows", "skips"), [
    pytest.param([("push", "a", GREEN)], True, id="passed on a push"),
    pytest.param([], False, id="no run"),
    pytest.param([("push", "b", GREEN)], False, id="another commit"),
    pytest.param([("push", "a", {"test": "success", "acceptance": "failure"})], False, id="a red run"),
    pytest.param([("push", "a", {"test": "cancelled", "acceptance": "cancelled"})], False, id="a cancelled run"),
    pytest.param([("push", "a", {"test": None, "acceptance": "success"})], False, id="a run still going"),
    pytest.param([("pull_request", "a", GREEN)], False, id="a pull request run"),
    pytest.param([("workflow_dispatch", "a", GREEN)], False, id="a run started by hand"),
    pytest.param([("push", "a", {"earlier": "success", "test": "skipped", "acceptance": "skipped", "deploy": "success"})], False,
                 id="a run that skipped its tests"),
    pytest.param(None, False, id="a failed lookup"),
    pytest.param([("push", "a", {"test": None}), ("push", "a", GREEN)], True, id="main's own run beside the branch's")])
def test_only_a_commit_that_passed_on_a_push_skips_the_tests(look, rows, skips):
    told = look(rows)
    assert told == ("passed=yes" if skips else "passed=no")
    for job in ("test", "acceptance-part"):
        assert holds(job, {"earlier": "success"}, passed=told.removeprefix("passed=")) is not skips, job


def test_only_main_asks_and_only_that_job_may_read_the_runs():
    assert holds("earlier", {})
    assert not holds("earlier", {}, github={**MAIN, "github.ref": "refs/heads/x"})
    assert not holds("earlier", {}, github={**MAIN, "github.event_name": "workflow_dispatch"})
    assert JOBS["earlier"]["outputs"] == {"passed": "${{ steps.look.outputs.passed }}"}
    assert JOBS["earlier"]["permissions"] == {"contents": "read", "actions": "read"} and CI["permissions"] == {"contents": "read"}
    assert [n for n, j in JOBS.items() if "permissions" in j] == ["earlier"]


def test_a_lookup_that_was_skipped_or_broke_runs_everything():
    for job, result in itertools.product(("test", "acceptance-part"), ("failure", "cancelled", "skipped")):
        for passed in ("", "no", "yes"):
            assert holds(job, {"earlier": result}, passed=passed), (job, result, passed)
        assert not holds(job, {"earlier": result}, cancelled=True)


# --- acceptance: one answer for the three scripts ---

def test_the_parts_are_the_three_scripts_and_one_red_part_stops_no_other():
    part = JOBS["acceptance-part"]
    assert part["strategy"] == {"fail-fast": False, "matrix": {"script": ["acceptance-local", "acceptance-gateway", "practice-move"]}}
    assert part["steps"][-1] == {"run": "bash scripts/${{ matrix.script }}.sh"}
    assert all((ROOT / "scripts" / f"{s}.sh").is_file() for s in part["strategy"]["matrix"]["script"])
    assert {"run": "bash scripts/test.sh"} in JOBS["test"]["steps"]


@pytest.mark.parametrize("parts", RESULTS)
@pytest.mark.parametrize("cancelled", [False, True])
def test_acceptance_is_red_unless_every_part_passed(parts, cancelled):
    for earlier, passed in (("success", "no"), ("failure", ""), ("cancelled", ""), ("skipped", "")):
        assert holds("acceptance", {"earlier": earlier, "acceptance-part": parts}, passed=passed, cancelled=cancelled)
    step = JOBS["acceptance"]["steps"][0]
    assert step["env"] == {"PARTS": "${{ needs.acceptance-part.result }}"}
    r = subprocess.run(["bash", "-e", "-c", step["run"]], env={**os.environ, "PARTS": parts}, capture_output=True)
    assert (r.returncode == 0) is (parts == "success")


def test_acceptance_is_skipped_only_with_its_parts():
    assert not holds("acceptance", {"earlier": "success", "acceptance-part": "skipped"}, passed="yes")


# --- deploy ---

def table() -> dict:
    """(test, acceptance) -> (deploys when `earlier` found a pass, deploys otherwise), from docs/install.md."""
    rows = re.findall(r"^\| (\w+) \| (\w+) \| (deploys|no) \| (deploys|no) \|$", (ROOT / "docs" / "install.md").read_text(), re.M)
    assert len(rows) == 16
    return {(t, a): (x == "deploys", y == "deploys") for t, a, x, y in rows}


def test_the_table_in_the_docs_is_what_deploy_does():
    said = table()
    assert set(said) == set(itertools.product(RESULTS, RESULTS))
    assert JOBS["deploy"]["needs"] == ["earlier", "test", "acceptance"]
    for (t, a), earlier, passed in itertools.product(said, RESULTS, ("yes", "no", "")):
        needs = {"earlier": earlier, "test": t, "acceptance": a}
        found = earlier == "success" and passed == "yes"
        assert holds("deploy", needs, passed=passed) is said[t, a][0 if found else 1], (needs, passed)
        assert not holds("deploy", needs, passed=passed, cancelled=True)
        for other in ({"github.ref": "refs/heads/x"}, {"github.event_name": "workflow_dispatch"}, {"github.event_name": "pull_request"}):
            assert not holds("deploy", needs, passed=passed, github={**MAIN, **other})


def test_the_table_lets_nothing_through_that_was_not_tested():
    assert {k for k, v in table().items() if v[1]} == {("success", "success")}
    assert {k for k, v in table().items() if v[0]} == {("success", "success"), ("skipped", "skipped")}


def test_the_rest_of_the_deploy_is_as_it_was():
    assert [n for n, j in JOBS.items() if "environment" in j] == ["deploy"] and JOBS["deploy"]["environment"] == "production"
    assert JOBS["deploy"]["concurrency"] == {"group": "production-deploy", "cancel-in-progress": False}
    steps = {s.get("name"): s for s in JOBS["deploy"]["steps"]}
    assert "git ls-remote" in steps["still main's head"]["run"]
    assert steps["deploy"]["if"] == "steps.head.outputs.deploy == '1'"
