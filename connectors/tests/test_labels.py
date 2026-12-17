"""Labels for the change type rules (docs/design-filing-format.md): the GitHub issue and PR legs send the
source's labels only with `[github] labels = true`, so a connector merged before the Worker that accepts
them never sends an unknown key (the Worker refuses unknown item fields)."""
from loopboard_connectors import cli, github, github_issues

AGENTS = {"builder-bot": "builder"}
PR = {"number": 51, "title": "ERP screens keep header and filters", "state": "open", "draft": False,
      "user": {"login": "builder-bot"}, "html_url": "https://github.com/owner/app/pull/51",
      "updated_at": "2026-11-12T07:00:00Z", "merged_at": None, "head": {"ref": "perf/erp-loading", "sha": "x"},
      "base": {"ref": "main"}, "body": None}

ISSUE = {"number": 7, "title": "New export screen", "state": "OPEN", "stateReason": None, "url": "https://x/7",
         "updatedAt": "2026-11-12T07:00:00Z", "author": {"login": "owner"},
         "labels": {"nodes": [{"name": "Enhancement"}, {"name": "ready-for-agent"}]},
         "assignees": {"nodes": []}, "closedByPullRequestsReferences": {"nodes": []}}


def issue(send):
    return github_issues.map_issue(ISSUE, repo="acme/app", project_key="DEMO", human="owner", agent_logins=AGENTS,
                                   repos={"acme/app": "DEMO"}, triage_waiting_on="human:owner", send_labels=send)


def test_issue_labels_only_when_enabled():
    assert issue(True).to_payload()["labels"] == ["Enhancement", "ready-for-agent"]
    assert "labels" not in issue(False).to_payload()


def test_pr_labels_only_when_enabled():
    pr = dict(PR, labels=[{"name": "security"}, {"name": "feature"}])
    i = github.map_pr(pr, checks=[], reviews=[], project_key="DEMO", human="owner", agent_logins=AGENTS,
                      live_branches=[], send_labels=True)
    assert i.to_payload()["labels"] == ["security", "feature"]
    i = github.map_pr(pr, checks=[], reviews=[], project_key="DEMO", human="owner", agent_logins=AGENTS,
                      live_branches=[])
    assert "labels" not in i.to_payload()
    # a PR without labels sends an empty list, so a removed label clears on Loopboard
    i = github.map_pr(dict(PR, labels=[]), checks=[], reviews=[], project_key="DEMO", human="owner",
                      agent_logins=AGENTS, live_branches=[], send_labels=True)
    assert i.to_payload()["labels"] == []


def test_labels_are_capped_to_the_worker_limits():
    many = dict(PR, labels=[{"name": f"l{n}"} for n in range(30)] + [{"name": "x" * 80}, {"name": ""}])
    i = github.map_pr(many, checks=[], reviews=[], project_key="DEMO", human="owner", agent_logins=AGENTS,
                      live_branches=[], send_labels=True)
    assert len(i.labels) == 20 and all(1 <= len(x) <= 50 for x in i.labels)


def test_config_flag_must_be_a_bool():
    assert cli.labels_flag({"labels": True}) is True
    assert cli.labels_flag({}) is False
    try:
        cli.labels_flag({"labels": "yes"})
    except cli.ConfigError as e:
        assert "labels" in str(e)
    else:
        raise AssertionError("expected ConfigError")
