"""Which open pull requests can be merged now, and what the others need first (loopboard#105)."""
import json

import pytest

from loopboard_connectors import github
from loopboard_connectors.contract import SourceError
from test_github import AGENTS, FIX, NOW

REPO = "owner/app"


def pr(n, *, draft=False, who="owner"):
    base = json.loads((FIX / "pulls.json").read_text())[3]
    return {**base, "number": n, "draft": draft, "user": {"login": who}, "head": {"ref": f"b{n}", "sha": f"s{n}"},
            "html_url": f"https://github.com/{REPO}/pull/{n}"}


def fetch(prs, runs=(), reviews=()):
    runs, reviews = dict(runs), dict(reviews)

    def get(url):
        if "/pulls?" in url:
            return prs
        if "/check-runs" in url:
            got = runs.get(int(url.split("/commits/s")[1].split("/")[0]), [])
            return {"total_count": len(got), "check_runs": got}
        if "/reviews" in url:
            return reviews.get(int(url.split("/pulls/")[1].split("/")[0]), [])
        raise AssertionError(url)
    return get


def said(mergeable="MERGEABLE", rollup="SUCCESS"):
    return {"mergeable": mergeable, "commits": {"nodes": [{"commit": {"statusCheckRollup": rollup and {"state": rollup}}}]}}


class Graph:
    """Answers each call with the next set of `{number: pull request}` (the last one again), or raises it."""
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, query, variables):
        assert variables == {"owner": "owner", "name": "app"}
        self.asked.append(sorted(int(p.split(":")[0]) for p in query.split(" p")[1:] if p.split(":")[0].isdigit()))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a if "errors" in a else {"data": {"repository": {f"p{n}": x for n, x in a.items()}}}


def states(prs, graph, slept=None, **kw):
    items = github.collect(fetch(prs, **kw), repos={REPO: "DEMO"}, human="owner", agent_logins=AGENTS, live_branches={}, lookback_days=14,
                           now=NOW, graphql=graph, sleep=(slept if slept is not None else []).append)
    return {int(i.external_id.split("#")[1]): (i.merge_state, i.waiting_on) for i in items}


def test_each_state_and_who_it_waits_on():
    fail, run = [{"status": "completed", "conclusion": "failure"}], [{"status": "in_progress", "conclusion": None}]
    ask = [{"user": {"login": "r"}, "state": "CHANGES_REQUESTED", "submitted_at": "2026-11-12T01:00:00Z"}]
    g = Graph({5: said(), 6: said("CONFLICTING"), 7: said(rollup="FAILURE"), 8: said(rollup="PENDING"), 9: said(rollup=None)})
    got = states([pr(1, draft=True), pr(2), pr(3), pr(4), *(pr(n) for n in range(5, 10))], g, runs={2: fail, 3: run}, reviews={4: ask})
    assert got == {1: ("draft", "source:github"), 2: ("checks_failed", "source:github"), 3: ("checks_running", "source:CI"),
                   4: ("changes_requested", "source:github"), 5: ("ready", "human:owner"), 6: ("conflict", "source:github"),
                   7: ("checks_failed", "source:github"), 8: ("checks_running", "source:CI"), 9: ("ready", "human:owner")}
    assert g.asked == [[5, 6, 7, 8, 9]]  # one call for the repo, only for those the checks and reviews left open


def test_a_known_author_agent_gets_its_own_pull_request_back():
    got = states([pr(1, draft=True, who="builder-bot"), pr(2, who="builder-bot")], Graph({2: said("CONFLICTING")}))
    assert got == {1: ("draft", "agent:builder"), 2: ("conflict", "agent:builder")}


def test_no_open_question_no_call():
    g = Graph({})
    states([pr(1, draft=True)], g)
    assert g.asked == []


def test_one_github_is_still_working_out_is_asked_once_more():
    slept = []
    g = Graph({1: said(), 2: said("UNKNOWN")}, {2: said("CONFLICTING")})
    assert states([pr(1), pr(2)], g, slept) == {1: ("ready", "human:owner"), 2: ("conflict", "source:github")}
    assert g.asked == [[1, 2], [2]] and slept == [github.MERGE_WAIT_SECONDS]
    g = Graph({1: said("UNKNOWN")})
    assert states([pr(1)], g) == {1: ("unknown", "human:owner")} and len(g.asked) == 2


@pytest.mark.parametrize("answer", [
    SourceError("GitHub query failed"), github.GitHubHTTPError(502), {"errors": [{"message": "x"}]}, {1: None}, {1: {"mergeable": "MERGEABLE"}}])
def test_an_unreadable_state_is_unknown_never_a_guess(answer):
    assert states([pr(1)], Graph(answer)) == {1: ("unknown", "human:owner")}


def test_without_the_query_the_state_is_unknown():
    assert states([pr(1)], None) == {1: ("unknown", "human:owner")}


def test_an_error_about_one_leaves_the_others():
    g = Graph({"errors": [{"path": ["repository", "p2"], "message": "x"}], "data": {"repository": {"p1": said(), "p2": None}}})
    assert states([pr(1), pr(2)], g) == {1: ("ready", "human:owner"), 2: ("unknown", "human:owner")}


def test_a_refused_login_stops_the_run():
    with pytest.raises(SourceError):
        states([pr(1)], Graph(github.GitHubHTTPError(401)))
