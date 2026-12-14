"""Project routing rules (docs/connectors.md § Routing rules): one repo or tenant, two projects."""
import json

import pytest

from loopboard_connectors import asks, cli, github, github_issues, kanban, orca, routing
from loopboard_connectors.contract import ConfigError

RULE = {"from": "LAW", "to": "CHECK", "words": ["cekmitra", "Cek Mitra", "intelxtual"]}
NOW = 1794556800  # 2026-11-12T08:00:00Z
TS = "2026-11-12T07:00:00Z"


def route(*rules):
    return routing.router(routing.parse_rules(list(rules) or [RULE]))


# --- the rule itself -------------------------------------------------------------------------------

def test_a_word_in_the_title_moves_the_item():
    assert route()("LAW", texts=["cekmitra: add the AHU guard"]) == "CHECK"


def test_no_word_keeps_the_project():
    assert route()("LAW", texts=["blog: new article on PKPU"]) == "LAW"


def test_words_match_without_case_spaces_dashes_or_underscores():
    r = route()
    assert r("LAW", texts=["Integra Law: CekMitra district runner"]) == "CHECK"
    assert r("LAW", texts=["cek-mitra page"]) == "CHECK"
    assert r("LAW", texts=["feat/cek_mitra_portal"]) == "CHECK"
    assert r("LAW", texts=["IntelXtual C17: search says what to do next"]) == "CHECK"


def test_any_text_counts_a_branch_or_label_too():
    assert route()("LAW", texts=["Add the order page", None, "wt/cekmitra-orders"]) == "CHECK"


def test_a_key_of_the_target_project_moves_the_item():
    r = route()
    assert r("LAW", texts=["Fix the order page"], keys=["CHECK-12"]) == "CHECK"
    assert r("LAW", texts=["Fix the order page"], keys=["CHECK-E3"]) == "CHECK"
    assert r("LAW", texts=["Fix the order page (CHECK-12)"]) == "CHECK"


def test_a_key_of_another_project_does_not_move_it():
    r = route()
    assert r("LAW", texts=["Fix the blog"], keys=["LAW-12"]) == "LAW"
    assert r("LAW", texts=["Fix the blog (CHECKS-12, XCHECK-4)"]) == "LAW"


def test_only_items_of_the_from_project_move():
    r = route()
    assert r("OTHER", texts=["cekmitra"]) == "OTHER"
    assert r(None, texts=["cekmitra"]) is None


def test_first_matching_rule_wins():
    r = route(RULE, {"from": "LAW", "to": "SITE", "words": ["blog"]})
    assert r("LAW", texts=["cekmitra blog widget"]) == "CHECK"
    assert r("LAW", texts=["blog: new post"]) == "SITE"


def test_no_rules_is_identity():
    r = routing.router([])
    assert r("LAW", texts=["cekmitra"]) == "LAW"


@pytest.mark.parametrize("bad", [
    {"to": "CHECK", "words": ["x"]},
    {"from": "LAW", "words": ["x"]},
    {"from": "law", "to": "CHECK", "words": ["x"]},
    {"from": "LAW", "to": "LAW", "words": ["x"]},
    {"from": "LAW", "to": "CHECK"},
    {"from": "LAW", "to": "CHECK", "words": []},
    {"from": "LAW", "to": "CHECK", "words": ["  "]},
    {"from": "LAW", "to": "CHECK", "words": "cekmitra"},
    {"from": "LAW", "to": "CHECK", "words": ["x"], "paths": ["apps/x"]},
    "not a table",
])
def test_bad_rules_are_config_errors(bad):
    with pytest.raises(ConfigError):
        routing.parse_rules([bad])


def test_rules_load_from_the_config_and_a_shared_file(tmp_path):
    (tmp_path / "routing.toml").write_text(
        '[[routing]]\nfrom = "LAW"\nto = "CHECK"\nwords = ["cekmitra"]\n')
    cfg = {"general": {"routing_file": "routing.toml"},
           "routing": [{"from": "LAW", "to": "SITE", "words": ["blog"]}]}
    rules = routing.load_rules(cfg, tmp_path / "connectors.toml")
    assert [(r.from_key, r.to_key) for r in rules] == [("LAW", "SITE"), ("LAW", "CHECK")]


def test_missing_routing_file_is_a_config_error(tmp_path):
    with pytest.raises(ConfigError):
        routing.load_rules({"general": {"routing_file": "nope.toml"}}, tmp_path / "c.toml")


def test_no_routing_config_gives_no_rules(tmp_path):
    assert routing.load_rules({}, tmp_path / "c.toml") == []


# --- each connector applies it ---------------------------------------------------------------------

def _pr(n, title, head="main-fix"):
    return {"number": n, "title": title, "state": "open", "draft": True, "user": {"login": "someone"},
            "html_url": f"https://github.com/owner/site/pull/{n}", "updated_at": TS,
            "head": {"ref": head, "sha": f"sha{n}"}, "base": {"ref": "main"}, "labels": []}


def _fetch(prs):
    def fetch(url):
        if "/pulls?" in url:
            return prs
        raise AssertionError(url)
    return fetch


def test_github_prs_route_by_title_and_branch():
    prs = [_pr(1, "cekmitra: add the order page"), _pr(2, "blog: new article"),
           _pr(3, "Add the order page", head="feat/cekmitra-orders"), _pr(4, "[CHECK-7] Fix search")]
    items = github.collect(_fetch(prs), repos={"owner/site": "LAW"}, human="owner", agent_logins={},
                           live_branches={}, lookback_days=14, now=NOW, route=route())
    got = {i.external_id: i.project_key for i in items}
    assert got == {"owner/site#1": "CHECK", "owner/site#2": "LAW", "owner/site#3": "CHECK", "owner/site#4": "CHECK"}
    # The branch is read for routing only: filing hints stay off, so it is not sent.
    assert all(i.branch is None for i in items)


def _issue(n, title, labels=()):
    return {"number": n, "title": title, "url": f"https://github.com/owner/site/issues/{n}", "state": "OPEN",
            "stateReason": None, "updatedAt": TS, "closedAt": None, "author": {"login": "owner"},
            "labels": {"nodes": [{"name": x} for x in labels]}, "assignees": {"nodes": []},
            "closedByPullRequestsReferences": {"nodes": []}}


def test_github_issues_route_by_title_and_labels():
    issues = [_issue(1, "Order page breaks on phones", labels=["cekmitra"]), _issue(2, "Blog author link"),
              _issue(3, "IntelXtual: AHU no-match copy")]

    def graphql(query, variables):
        nodes = issues if variables["states"] == ["OPEN"] else []
        return {"data": {"repository": {"issues": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}}}
    items = github_issues.collect(graphql, repos={"owner/site": "LAW"}, human="owner", agent_logins={},
                                  lookback_days=14, triage_waiting_on="agent:hermes", now=NOW, route=route())
    assert {i.external_id: i.project_key for i in items} == {
        "owner/site#1": "CHECK", "owner/site#2": "LAW", "owner/site#3": "CHECK"}


def test_kanban_cards_route_by_title():
    tasks = [{"id": "t_1", "status": "todo", "title": "Integra Law: CekMitra district runner", "tenant": "law",
              "created_at": 1794550000},
             {"id": "t_2", "status": "todo", "title": "Integra Law: blog author links", "tenant": "law",
              "created_at": 1794550000}]

    def run_cli(argv):
        return json.dumps(tasks) if "list" in argv else json.dumps({"events": []})
    items = kanban.collect(run_cli, human="owner", tenants={"law": "LAW"}, board=None, route=route())
    assert {i.external_id: i.project_key for i in items} == {"t_1": "CHECK", "t_2": "LAW"}


def _orca_item(n, title, description="", worker_title="Worker"):
    return {"number": n, "title": title, "description": description, "status": "in_progress",
            "createdAt": 1794550000000, "updatedAt": 1794550000000,
            "links": [{"kind": "pr", "ref": f"owner/site#{n}"},
                      {"kind": "dispatch", "ref": f"ctx_{n}", "state": "working", "agent": "coder",
                       "title": worker_title, "startedAt": 1794550000000}]}


def test_orca_items_and_their_workers_route_together():
    raws = [_orca_item(1, "Order page", description="The cekmitra order page"),
            _orca_item(2, "Blog author links"), _orca_item(3, "Search limits", worker_title="IntelXtual search")]

    def run_cli(argv):
        return json.dumps({"ok": True, "result": {"items": raws}})
    items = orca.collect(run_cli, cli="orca", bot="Pinot", prefix="pinot", human="owner",
                         repos={"owner/site": "LAW"}, aliases={}, now=NOW, route=route())
    got = {i.external_id: i.project_key for i in items}
    assert got == {"pinot#1": "CHECK", "pinot#1/ctx_1": "CHECK", "pinot#2": "LAW", "pinot#2/ctx_2": "LAW",
                   "pinot#3": "CHECK", "pinot#3/ctx_3": "CHECK"}


def test_asks_route_by_question(tmp_path):
    f = tmp_path / "asks.json"
    f.write_text(json.dumps({"asks": [
        {"code": "D-1", "question": "Ship the CekMitra order page?", "project": "integra law", "status": "open",
         "updated_at": NOW},
        {"code": "D-2", "question": "Publish the blog post?", "project": "integra law", "status": "open",
         "updated_at": NOW}]}))
    items = asks.collect(f, source="hermes-asks", human="owner", projects={"integra law": "LAW"},
                         default_project="LAW", route=route())
    assert {i.external_id: i.project_key for i in items} == {"D-1": "CHECK", "D-2": "LAW"}


# --- the CLI reads the rules from the config -------------------------------------------------------

class Poster:
    def __init__(self):
        self.items = []

    def __call__(self, url, body, headers):
        payload = json.loads(body)
        self.items += payload["items"]
        n = len(payload["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0}


def test_cli_github_routes_with_the_config_rules(tmp_path, capsys):
    (tmp_path / "routing.toml").write_text(
        '[[routing]]\nfrom = "LAW"\nto = "CHECK"\nwords = ["cekmitra", "intelxtual"]\n')
    p = tmp_path / "github.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 '[general]\nhuman = "owner"\nrouting_file = "routing.toml"\n'
                 '[github]\ntoken_env = "GH_TOKEN"\n[github.repos]\n"owner/site" = "LAW"\n')
    post = Poster()
    code = cli.main(["sync", "github", "--config", str(p)], env={"LB_TOKEN": "lb_x", "GH_TOKEN": "ghp_x"},
                    post=post, fetch_json=_fetch([_pr(1, "cekmitra: order page"), _pr(2, "blog: new post")]),
                    now=NOW)
    assert code == 0, capsys.readouterr()
    assert {i["external_id"]: i["project_key"] for i in post.items} == {"owner/site#1": "CHECK",
                                                                       "owner/site#2": "LAW"}


def test_cli_orca_takes_the_rules_of_its_repos_from_file(tmp_path, capsys):
    (tmp_path / "routing.toml").write_text('[[routing]]\nfrom = "LAW"\nto = "CHECK"\nwords = ["cekmitra"]\n')
    (tmp_path / "github.toml").write_text('[general]\nrouting_file = "routing.toml"\n'
                                          '[github.repos]\n"owner/site" = "LAW"\n')
    p = tmp_path / "orca.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 '[orca]\nbot = "Pinot"\nrepos_from = "github.toml"\n')
    raws = [_orca_item(1, "cekmitra order page"), _orca_item(2, "Blog author links")]
    post = Poster()
    code = cli.main(["sync", "orca", "--config", str(p)], env={"LB_TOKEN": "lb_x"}, post=post,
                    run_cli=lambda argv: json.dumps({"ok": True, "result": {"items": raws}}), now=NOW)
    assert code == 0, capsys.readouterr()
    got = {i["external_id"]: i["project_key"] for i in post.items}
    assert (got["pinot#1"], got["pinot#2"]) == ("CHECK", "LAW")


def test_cli_bad_rule_exits_2_and_posts_nothing(tmp_path, capsys):
    p = tmp_path / "github.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 '[github]\ntoken_env = "GH_TOKEN"\n[github.repos]\n"owner/site" = "LAW"\n'
                 '[[routing]]\nfrom = "LAW"\nto = "CHECK"\nwords = []\n')
    post = Poster()
    code = cli.main(["sync", "github", "--config", str(p)], env={"LB_TOKEN": "lb_x", "GH_TOKEN": "ghp_x"},
                    post=post, fetch_json=_fetch([_pr(1, "cekmitra: order page")]), now=NOW)
    assert code == 2 and post.items == []
    assert "routing" in json.loads(capsys.readouterr().out.strip().splitlines()[-1])["error"]
