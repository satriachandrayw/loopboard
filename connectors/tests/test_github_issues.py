"""GitHub issues as the ingest stage: source `github-issues` (docs/design-lifecycle-connectors.md, Part 3)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from loopboard_connectors import cli, github, github_issues
from loopboard_connectors.contract import SourceError

FIX = Path(__file__).parent / "fixtures" / "github-issues"
NOW = 1_800_000_000
TOKEN = "lb_issuestoken"
GH_TOKEN = "ghp_secretvalue"
REPOS = {"acme/app": "DEMO"}
AGENTS = {"builder-bot": "builder"}


class Replay:
    """Answers the leg's GraphQL calls from the fixture pages and records every call."""

    def __init__(self, pages=None):
        self.calls = []
        self.pages = pages or {}

    def __call__(self, query, variables):
        self.calls.append((query, variables))
        key = ("open" if variables["states"] == ["OPEN"] else "closed") + "-" + {
            None: "1", "c1": "2", "c2": "2"}[variables.get("after")]
        if key in self.pages:
            return self.pages[key]
        path = FIX / f"{key}.json"
        if not path.exists():
            return {"data": {"repository": {"issues": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                                       "nodes": []}}}}
        return json.loads(path.read_text())


def collect(fetch=None, **over):
    kw = dict(repos=REPOS, human="owner", agent_logins=AGENTS, lookback_days=14,
              triage_waiting_on="human:owner", now=NOW)
    kw.update(over)
    return github_issues.collect(fetch or Replay(), **kw)


def by_id():
    return {i.external_id: i for i in collect()}


def raw(n=1, *, state="OPEN", reason=None, labels=(), assignees=(), author="alice", prs=()):
    return {"number": n, "title": "T", "url": f"https://github.com/acme/app/issues/{n}", "state": state,
            "stateReason": reason, "updatedAt": "2027-01-14T08:00:00Z",
            "closedAt": "2027-01-14T08:00:00Z" if state == "CLOSED" else None,
            "author": {"login": author} if author else None,
            "labels": {"nodes": [{"name": x} for x in labels]},
            "assignees": {"nodes": [{"login": x} for x in assignees]},
            "closedByPullRequestsReferences": {"nodes": [
                {"number": num, "repository": {"nameWithOwner": r}} for r, num in prs]}}


def mapped(r, triage_waiting_on="human:owner", **kw):
    return github_issues.map_issue(r, repo="acme/app", project_key="DEMO", human="owner", agent_logins=AGENTS,
                                   repos=REPOS, triage_waiting_on=triage_waiting_on, **kw)


@pytest.mark.parametrize("kw,cat,waiting,reason", [
    (dict(state="CLOSED", reason="COMPLETED", labels=["blocked"]), "done", None, None),
    (dict(state="CLOSED", reason="NOT_PLANNED"), "canceled", None, None),
    (dict(state="CLOSED", reason="DUPLICATE"), "canceled", None, None),
    (dict(labels=["wontfix", "blocked"]), "canceled", None, None),
    (dict(labels=["blocked", "needs-info"]), "blocked", "source:github", "other"),
    # needs-info waits on the reporter: an outside reporter answers on the issue (source:github, never
    # human:<login>, which reads as the owner); an agent's or the owner's own report goes to the
    # needs-info waiter (the triage waiter when none is set), since the owner cannot owe himself info
    (dict(labels=["needs-info"]), "blocked", "source:github", "needs_input"),
    (dict(labels=["needs-info"], author="builder-bot"), "blocked", "agent:triager", "needs_input"),
    (dict(labels=["needs-info"], author="owner"), "blocked", "agent:triager", "needs_input"),
    (dict(labels=["needs-info"], author=None), "blocked", "agent:triager", "needs_input"),
    (dict(labels=["ready-for-agent"], assignees=["alice", "builder-bot"]), "todo", "agent:builder", None),
    (dict(labels=["ready-for-agent"], assignees=["alice"]), "todo", "source:github", None),
    (dict(labels=["ready-for-human"], assignees=["builder-bot", "alice"]), "todo", "human:alice", None),
    (dict(labels=["ready-for-human"]), "todo", "human:owner", None),
    (dict(assignees=["builder-bot"]), "todo", "agent:builder", None),
    (dict(assignees=["alice"]), "todo", "human:alice", None),
    (dict(labels=["needs-triage"]), "backlog", "agent:triager", None),
    (dict(labels=["bug"]), "backlog", "agent:triager", None),
])
def test_issue_status_table(kw, cat, waiting, reason):
    i = mapped(raw(**kw), triage_waiting_on="agent:triager")
    assert (i.status_category, i.waiting_on, i.blocked_reason) == (cat, waiting, reason)
    assert i.source == "github-issues" and i.raw_status


@pytest.mark.parametrize("author", ["builder-bot", "owner", None])
def test_needs_info_from_an_agent_or_the_owner_waits_on_the_needs_info_waiter(author):
    i = mapped(raw(labels=["needs-info"], author=author), triage_waiting_on="agent:triager",
               needs_info_waiting_on="agent:helper")
    assert (i.waiting_on, i.raw_status) == ("agent:helper", "needs-info")
    # an outside reporter still answers on the issue
    assert mapped(raw(labels=["needs-info"]), needs_info_waiting_on="agent:helper").waiting_on == "source:github"


def test_owner_login_matches_ignoring_case():
    i = mapped(raw(labels=["needs-info"], author="Owner"), triage_waiting_on="agent:triager")
    assert i.waiting_on == "agent:triager"


def test_ready_for_human_still_waits_on_the_owner():
    i = mapped(raw(labels=["ready-for-human", "needs-triage"]), triage_waiting_on="agent:triager",
               needs_info_waiting_on="agent:helper")
    assert (i.status_category, i.waiting_on, i.own_task) == ("todo", "human:owner", True)


def test_labels_match_ignoring_case():
    assert mapped(raw(labels=["Ready-For-Agent"])).status_category == "todo"


def test_item_fields():
    i = mapped(raw(7, assignees=["builder-bot"]))
    assert (i.external_id, i.url, i.owner, i.project_key, i.last_activity_at) == (
        "acme/app#7", "https://github.com/acme/app/issues/7", "agent:builder", "DEMO", "2027-01-14T08:00:00Z")
    assert mapped(raw(7)).owner is None
    assert i.next_step is None and i.question is None


def test_title_key_prefix():
    i = by_id()["acme/app#5"]
    assert (i.epic_key, i.title) == ("DEMO-E2", "Add export")


def test_own_task_only_when_triaged():
    items = by_id()
    own = {k for k, i in items.items() if i.own_task}
    # labels blocked / needs-info / ready-for-agent / ready-for-human, an assignee, or a closing PR
    assert own == {"acme/app#3", "acme/app#4", "acme/app#5", "acme/app#6", "acme/app#7", "acme/app#8",
                   "acme/app#10", "acme/app#11", "acme/app#12"}
    for k, i in items.items():
        p = i.to_payload()
        if k in own:
            assert p["own_task"] is True
            assert p["task_description"] == f"Created from https://github.com/acme/app/issues/{k.split('#')[1]}"
            assert "task_done_when" not in p
        else:
            assert not {"own_task", "task_description", "claims"} & set(p), k


def test_untriaged_issues_wait_on_the_triage_waiter():
    i = collect(triage_waiting_on="agent:triager")
    assert {x.external_id: x.waiting_on for x in i}["acme/app#1"] == "agent:triager"


def test_a_project_can_have_its_own_triage_waiter():
    def fetch(query, variables):
        nodes = [raw(1, labels=["needs-triage"]), raw(2, labels=["needs-info"], author="owner")] \
            if variables["states"] == ["OPEN"] else []
        return {"data": {"repository": {"issues": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                                   "nodes": nodes}}}}
    items = collect(fetch, repos={"acme/app": "DEMO", "acme/site": "SITE"}, triage_waiting_on="agent:hermes",
                    triage_by_project={"DEMO": "agent:CTO"})
    got = {(i.project_key, i.external_id.split("#")[1]): i.waiting_on for i in items}
    assert got == {("DEMO", "1"): "agent:CTO", ("DEMO", "2"): "agent:CTO",
                   ("SITE", "1"): "agent:hermes", ("SITE", "2"): "agent:hermes"}
    # a needs-info waiter, when set, wins over the project's triage waiter for needs-info only
    items = collect(fetch, repos={"acme/app": "DEMO"}, triage_waiting_on="agent:hermes",
                    triage_by_project={"DEMO": "agent:CTO"}, needs_info_waiting_on="agent:hermes")
    assert [i.waiting_on for i in items] == ["agent:CTO", "agent:hermes"]


def test_claims_closing_prs_in_watched_repos_only():
    items = by_id()
    assert items["acme/app#10"].claims == ["github:acme/app#20"]  # repo name matched ignoring case
    assert items["acme/app#12"].claims == ["github:acme/app#21"]
    assert items["acme/app#11"].claims is None and items["acme/app#11"].own_task is True


def test_claims_use_the_config_repo_name_and_skip_duplicates():
    i = github_issues.map_issue(raw(prs=[("ACME/site", 4), ("acme/site", 4), ("acme/app", 9)]), repo="acme/app",
                                project_key="DEMO", human="owner", agent_logins=AGENTS,
                                repos={"acme/app": "DEMO", "Acme/Site": "SITE"}, triage_waiting_on="human:owner")
    assert i.claims == ["github:Acme/Site#4", "github:acme/app#9"]


def test_closed_outside_lookback_not_sent():
    ids = set(by_id())
    assert {"acme/app#12", "acme/app#13"} <= ids
    assert "acme/app#14" not in ids  # updated in the window, closed before it
    assert "acme/app#15" not in ids
    assert "acme/app#1" in ids  # open issues are sent whatever their age
    assert len(ids) == 13


def test_pages_follow_end_cursor():
    fetch = Replay()
    collect(fetch)
    opened = [v for _, v in fetch.calls if v["states"] == ["OPEN"]]
    assert [v.get("after") for v in opened] == [None, "c1"]
    # closed pages stop once a page ends before the lookback window, even with a next page
    closed = [v for _, v in fetch.calls if v["states"] == ["CLOSED"]]
    assert [v.get("after") for v in closed] == [None]
    assert {(v["owner"], v["name"]) for _, v in fetch.calls} == {("acme", "app")}


def test_too_many_pages_is_a_source_error(monkeypatch):
    monkeypatch.setattr(github_issues, "MAX_PAGES", 1)
    with pytest.raises(SourceError, match="too many issues to fetch"):
        collect()


def test_query_has_no_body_field():
    fetch = Replay()
    collect(fetch)
    for query, _ in fetch.calls:
        assert "body" not in query.lower()
        assert "closedByPullRequestsReferences" in query


@pytest.mark.parametrize("resp", [
    {"errors": [{"type": "NOT_FOUND", "message": "Could not resolve to a Repository"}]},
    {"data": {"repository": None}},
    {"data": None},
    ["not", "an", "object"],
])
def test_graphql_errors_are_source_errors(resp):
    with pytest.raises(SourceError, match="GitHub GraphQL error|unexpected GitHub response"):
        collect(Replay({"open-1": resp}))


def test_graphql_error_names_no_secret():
    with pytest.raises(SourceError) as ei:
        collect(Replay({"open-1": {"errors": [{"message": f"bad credentials {GH_TOKEN}"}]}}))
    assert str(ei.value) == "GitHub GraphQL error"


def test_a_malformed_issue_is_left_out():
    page = json.loads((FIX / "open-1.json").read_text())
    gone = page["data"]["repository"]["issues"]["nodes"][0].pop("number")
    got = {i.external_id for i in collect(Replay({"open-1": page}))}
    assert got == set(by_id()) - {f"acme/app#{gone}"}


# --- the GraphQL client: POST, same User-Agent and retry rules as the REST GETs ---

def _graphql_server(responses):
    calls = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            status, body = responses[min(len(calls), len(responses) - 1)]
            n = int(self.headers.get("Content-Length") or 0)
            calls.append((self.path, dict(self.headers), json.loads(self.rfile.read(n))))
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


def test_graphql_client_posts_query_with_user_agent_and_retries_5xx():
    srv, calls = _graphql_server([(502, {}), (200, {"data": {"ok": True}})])
    try:
        base = f"http://127.0.0.1:{srv.server_port}/"
        gql = github.default_graphql(GH_TOKEN, url=base + "graphql", allowed_prefix=base, sleep=lambda s: None)
        assert gql("query { viewer { login } }", {"a": 1}) == {"data": {"ok": True}}
        assert len(calls) == 2
        path, headers, body = calls[-1]
        assert path == "/graphql" and body == {"query": "query { viewer { login } }", "variables": {"a": 1}}
        assert headers["Authorization"] == f"Bearer {GH_TOKEN}"
        assert headers["User-Agent"].startswith("loopboard-connectors/")
        assert "urllib" not in headers["User-Agent"].lower()
    finally:
        srv.shutdown()


def test_graphql_client_fails_at_once_on_4xx():
    srv, calls = _graphql_server([(401, {"message": "Bad credentials"})])
    try:
        base = f"http://127.0.0.1:{srv.server_port}/"
        gql = github.default_graphql(GH_TOKEN, url=base + "graphql", allowed_prefix=base, sleep=lambda s: None)
        with pytest.raises(github.GitHubHTTPError) as ei:
            gql("query { x }", {})
        assert len(calls) == 1 and GH_TOKEN not in str(ei.value)
    finally:
        srv.shutdown()


def test_graphql_client_default_url():
    assert github.GRAPHQL_URL == "https://api.github.com/graphql"


# --- CLI leg ---

class Poster:
    def __init__(self):
        self.calls = []

    def __call__(self, url, body, headers):
        payload = json.loads(body)
        self.calls.append((url, payload, headers))
        n = len(payload["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0, "own_tasks": 3}


def cfg(tmp_path, issues='[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\n'):
    p = tmp_path / "config.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 '[general]\nhuman = "owner"\n'
                 '[github]\ntoken_env = "GH_TOKEN"\nlookback_days = 3\n'
                 '[github.repos]\n"acme/app" = "DEMO"\n[github.agents]\nbuilder-bot = "builder"\n' + issues)
    return p


def run(tmp_path, capsys, *extra, env=None, post=None, fetch=None, config=None):
    e = {"LB_TOKEN": "lb_prtoken", "LB_ISSUES_TOKEN": TOKEN, "GH_TOKEN": GH_TOKEN} if env is None else env
    code = cli.main(["sync", "github-issues", "--config", str(config or cfg(tmp_path)), *extra], env=e,
                    post=post, graphql=fetch or Replay(), now=NOW)
    out = capsys.readouterr().out
    return code, json.loads(out.strip().splitlines()[-1])


def test_cli_github_issues_happy_path(tmp_path, capsys):
    post = Poster()
    code, s = run(tmp_path, capsys, post=post)
    assert code == 0, s
    assert (s["connector"], s["collected"], s["open"], s["own_task"], s["claims"], s["posts"], s["dry_run"]) == (
        "github-issues", 13, 11, 9, 2, 1, False)
    assert s["own_tasks"] == 3 and s["accepted"] == 13
    url, payload, headers = post.calls[0]
    assert url == "https://lb.example.test/api/ingest" and payload["source"] == "github-issues"
    assert headers["Authorization"] == f"Bearer {TOKEN}"  # the [github.issues] token, not the PR leg's
    assert headers["User-Agent"].startswith("loopboard-connectors/")


def test_cli_lookback_comes_from_the_issues_table_not_the_pr_leg(tmp_path, capsys):
    # [github] lookback_days = 3 is the PR leg's; issues default to 14 days
    _, s = run(tmp_path, capsys, "--dry-run")
    assert s["collected"] == 13
    _, s = run(tmp_path, capsys, "--dry-run", config=cfg(
        tmp_path, '[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\nlookback_days = 1\n'))
    assert s["collected"] == 12  # #13 closed 2 days ago drops out
    _, s = run(tmp_path, capsys, "--dry-run", "--lookback-days", "30")
    assert s["collected"] == 15


def test_cli_triage_waiting_on(tmp_path, capsys):
    post = Poster()
    run(tmp_path, capsys, post=post, config=cfg(
        tmp_path, '[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\ntriage_waiting_on = "agent:triager"\n'))
    first = {i["external_id"]: i for i in post.calls[0][1]["items"]}["acme/app#1"]
    assert first["waiting_on"] == "agent:triager"


def test_cli_triage_by_project_and_needs_info_waiter(tmp_path, capsys):
    post = Poster()
    code, s = run(tmp_path, capsys, post=post, config=cfg(
        tmp_path, '[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\ntriage_waiting_on = "agent:hermes"\n'
                  'needs_info_waiting_on = "agent:helper"\n[github.issues.triage_by_project]\nDEMO = "agent:CTO"\n'))
    assert code == 0, s
    got = {i["external_id"]: i["waiting_on"] for i in post.calls[0][1]["items"]}
    assert got["acme/app#1"] == "agent:CTO"  # untriaged: the project's triage waiter
    assert got["acme/app#4"] == "agent:helper"  # needs-info reported by an agent
    assert got["acme/app#7"] == "human:owner"  # ready-for-human stays on the owner


def test_cli_dry_run_posts_nothing_and_needs_no_ingest_token(tmp_path, capsys):
    post = Poster()
    code, s = run(tmp_path, capsys, "--dry-run", post=post, env={"GH_TOKEN": GH_TOKEN})
    assert code == 0 and s["dry_run"] is True and s["posts"] == 0 and post.calls == []


@pytest.mark.parametrize("issues,env,msg", [
    ("", None, "[github.issues] token_env is not configured"),
    ('[github.issues]\ntoken_env = "NOPE"\n', None, "[github.issues] token environment variable is not set"),
    ('[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\nlookback_days = 0\n', None,
     "[github.issues] lookback_days must be a positive integer"),
    ('[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\ntriage_waiting_on = "owner"\n', None,
     "[github.issues] triage_waiting_on must look like human:<name>, agent:<name> or source:<name>"),
    ('[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\nneeds_info_waiting_on = "hermes"\n', None,
     "[github.issues] needs_info_waiting_on must look like human:<name>, agent:<name> or source:<name>"),
    ('[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\n[github.issues.triage_by_project]\nDEMO = "CTO"\n', None,
     "[github.issues.triage_by_project] values must look like human:<name>, agent:<name> or source:<name>"),
    ('[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\ntriage_by_project = "agent:CTO"\n', None,
     "[github.issues.triage_by_project] values must look like human:<name>, agent:<name> or source:<name>"),
    ('[github.issues]\ntoken_env = "LB_ISSUES_TOKEN"\n', {"LB_ISSUES_TOKEN": TOKEN},
     "GitHub token environment variable is not set"),
])
def test_cli_config_errors_exit_2(tmp_path, capsys, issues, env, msg):
    post = Poster()
    code, s = run(tmp_path, capsys, post=post, env=env, config=cfg(tmp_path, issues))
    assert (code, s) == (2, {"connector": "github-issues", "error": msg}) and post.calls == []


def test_cli_source_error_exit_1_and_no_secret(tmp_path, capsys):
    post = Poster()
    code, s = run(tmp_path, capsys, post=post, fetch=Replay({"open-1": {"errors": [{"message": GH_TOKEN}]}}))
    assert code == 1 and s == {"connector": "github-issues", "error": "GitHub GraphQL error"}
    assert post.calls == []


def test_cli_ingest_rejected_exit_3(tmp_path, capsys):
    from loopboard_connectors.contract import IngestRejected

    def post(url, body, headers):
        raise IngestRejected(403, "forbidden")
    code, s = run(tmp_path, capsys, post=post)
    assert code == 3 and s == {"connector": "github-issues", "error": "ingest rejected (HTTP 403)"}


def test_example_config_parses_for_github_issues(tmp_path, capsys):
    example = tmp_path / "config.toml"
    example.write_text((Path(__file__).parent.parent / "config.example.toml").read_text())
    post = Poster()
    code, s = run(tmp_path, capsys, env={"GITHUB_TOKEN": GH_TOKEN, "LOOPBOARD_TOKEN_ISSUES": TOKEN}, post=post,
                  config=example)
    assert code == 0, s
    assert post.calls[0][2]["Authorization"] == f"Bearer {TOKEN}"
    assert post.calls[0][1]["items"][0]["external_id"].startswith("owner/app#")
