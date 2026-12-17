"""Source text (docs/design-source-text.md): the GitHub issues leg and the Kanban connector send the issue or
card body only with `send_body = true`, so a connector merged before the Worker that accepts `body` keeps
syncing."""
import ast
import json
import pathlib

import pytest

from loopboard_connectors import cli, contract, github_issues, kanban
from loopboard_connectors.contract import BODY_MAX, ConfigError

ISSUE = {"number": 8, "title": "Cards get text", "url": "https://github.com/acme/app/issues/8", "state": "OPEN",
         "updatedAt": "2026-12-14T09:00:00Z", "author": {"login": "owner"}, "body": "Summary.\r\n\r\nDone when: ok.",
         "labels": {"nodes": [{"name": "ready-for-agent"}]}, "assignees": {"nodes": []},
         "closedByPullRequestsReferences": {"nodes": []}}


def issue(raw=ISSUE, **kw):
    return github_issues.map_issue(raw, repo="acme/app", project_key="DEMO", human="owner", agent_logins={},
                                   repos={"acme/app": "DEMO"}, triage_waiting_on="human:owner", **kw)


def card(body="## Goal\n\nShip it.", **kw):
    task = {"id": "t_1", "title": "[DEMO-E1] Card", "status": "ready", "assignee": "coder", "tenant": "demo",
            "created_at": 1762900000, "started_at": None, "completed_at": None, "body": body}
    return kanban.map_task(task, {"task": task, "events": []}, human="owner", tenants={"demo": "DEMO"}, **kw)


def test_issue_body_only_when_enabled():
    assert issue(send_body=True).to_payload()["body"] == "Summary.\r\n\r\nDone when: ok."
    assert "body" not in issue().to_payload()


def test_issue_without_body_sends_an_empty_one():
    assert issue({**ISSUE, "body": None}, send_body=True).to_payload()["body"] == ""


def test_issue_query_reads_the_body_only_when_enabled():
    seen = []

    def graphql(query, variables):
        seen.append(query)
        return {"data": {"repository": {"issues": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                                   "nodes": [ISSUE] if variables["states"] == ["OPEN"] else []}}}}

    items = github_issues.collect(graphql, repos={"acme/app": "DEMO"}, human="owner", agent_logins={},
                                  lookback_days=14, triage_waiting_on="human:owner", now=1_800_000_000,
                                  send_body=True)
    assert items[0].body == ISSUE["body"] and all(" body" in q for q in seen)
    seen.clear()
    items = github_issues.collect(graphql, repos={"acme/app": "DEMO"}, human="owner", agent_logins={},
                                  lookback_days=14, triage_waiting_on="human:owner", now=1_800_000_000)
    assert items[0].body is None and not any("body" in q for q in seen)


def test_card_body_only_when_enabled():
    assert card(send_body=True).to_payload()["body"] == "## Goal\n\nShip it."
    assert "body" not in card().to_payload()
    assert card(None, send_body=True).to_payload()["body"] == ""


def test_long_text_is_cut_to_the_worker_limit():
    assert len(card("x" * (BODY_MAX + 50), send_body=True).body) == BODY_MAX
    assert len(issue({**ISSUE, "body": "y" * (BODY_MAX + 1)}, send_body=True).body) == BODY_MAX


def long_card_body():
    rounds = "".join(f"## Review round {n} (agent, 2 Jan 2026): DONE\n\n{'Fix the return path. ' * 400}\n\n"
                     f"### A. Host run r{n}\n\nOne test fails.\n\n" for n in (3, 2, 1))
    return rounds + "# Bilingual public pages\n\n## Goal\n\nServe English at / and Indonesian at /id/.\n"


def test_a_long_card_keeps_its_own_text_before_the_cut():
    body = long_card_body()
    assert len(body) > BODY_MAX
    sent = card(body, send_body=True).body
    assert len(sent) <= BODY_MAX
    # The brief that sat under three review rounds leads; the rounds follow, in order, until the cut.
    assert sent.startswith("# Bilingual public pages\n\n## Goal\n\nServe English at / and Indonesian at /id/.\n")
    assert sent.index("## Review round 3") < sent.index("## Review round 2") and "### A. Host run r3" in sent


def test_a_card_within_the_limit_is_sent_as_written():
    body = "## Review round 1\n\nSame scope.\n\n## Goal\n\nShip it."
    assert card(body, send_body=True).body == body


def test_an_issue_over_the_limit_is_cut_as_before():
    body = "## Review round 1\n\n" + "z" * BODY_MAX
    assert issue({**ISSUE, "body": body}, send_body=True).body == body[:BODY_MAX]


def test_the_run_note_rule_matches_the_worker():
    """The connector reads the same run-note headings as the Worker's goal rule (worker/.../source_text.py)."""
    worker = pathlib.Path(__file__).resolve().parents[2] / "worker/src/loopboard/source_text.py"
    values = [ast.literal_eval(n.value) for n in ast.parse(worker.read_text()).body
              if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "RUN_NOTE" for t in n.targets)]
    assert values == [contract.RUN_NOTE]


def test_kanban_collect_passes_the_flag():
    task = {"id": "t_1", "title": "Card", "status": "ready", "assignee": None, "tenant": "demo",
            "created_at": 1762900000, "started_at": None, "completed_at": None, "body": "Text."}

    def run(argv):
        return json.dumps([task]) if "list" in argv else json.dumps({"task": task, "events": []})

    assert kanban.collect(run, human="owner", tenants={}, board=None, send_body=True)[0].body == "Text."
    assert kanban.collect(run, human="owner", tenants={}, board=None)[0].body is None


def test_body_flag():
    assert cli.body_flag({"send_body": True}, "kanban") is True
    assert cli.body_flag({}, "kanban") is False
    with pytest.raises(ConfigError, match=r"\[github.issues\] send_body"):
        cli.body_flag({"send_body": "yes"}, "github.issues")


def test_cli_kanban_sends_the_body_with_the_flag(tmp_path):
    task = {"id": "t_1", "title": "Card", "status": "ready", "assignee": None, "tenant": "demo",
            "created_at": 1762900000, "started_at": None, "completed_at": None, "body": "Text."}
    cfg = tmp_path / "k.toml"
    cfg.write_text('[loopboard]\nurl = "https://lb.example.com"\ntoken_env = "LB"\n'
                   '[kanban]\nsend_body = true\n[kanban.tenants]\ndemo = "DEMO"\n')
    sent = []

    def post(url, body, headers):
        sent.append(json.loads(body))
        return {"accepted": 1}

    def run(argv):
        return json.dumps([task]) if "list" in argv else json.dumps({"task": task, "events": []})

    assert cli.main(["sync", "kanban", "--config", str(cfg)], env={"LB": "lb_x"}, post=post, run_cli=run) == 0
    assert sent[0]["items"][0]["body"] == "Text."
