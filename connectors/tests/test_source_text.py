"""Source text (docs/design-source-text.md): the GitHub, GitHub issues, Kanban and Paperclip connectors send the
source's body only with `send_body = true`, so a connector merged before the Worker that accepts `body` keeps
syncing. Paperclip's own tests are in test_paperclip.py."""
import ast
import json
import pathlib

import pytest

from loopboard_connectors import cli, contract, github, github_issues, kanban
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


# --- GitHub pull requests ---

NOW = 1_800_000_000  # 2027-01-15T08:00:00Z
FRESH, IDLE = "2027-01-14T08:00:00Z", "2026-11-01T08:00:00Z"


def pull(number=5, updated=FRESH, state="open", body="## Summary\r\n\r\nUploads retry.", **over):
    return {"number": number, "title": f"feat: change {number}", "state": state, "draft": True,
            "user": {"login": "owner"}, "html_url": f"https://github.com/acme/app/pull/{number}",
            "updated_at": updated, "merged_at": None, "head": {"ref": "feat/x", "sha": f"sha{number}"},
            "base": {"ref": "main"}, "body": body, **over}


class Pulls:
    """GitHub's pulls listing: `state`, `direction` and `per_page` as asked, every URL recorded."""

    def __init__(self, *prs):
        self.prs, self.urls = prs, []

    def __call__(self, url):
        self.urls.append(url)
        if "/check-runs" in url:
            return {"total_count": 0, "check_runs": []}
        if "/reviews" in url:
            return []
        q = dict(p.split("=") for p in url.split("?")[1].split("&"))
        rows = [p for p in self.prs if q["state"] in ("all", p["state"])]
        rows.sort(key=lambda p: p["updated_at"], reverse=q["direction"] == "desc")
        n, page = int(q["per_page"]), int(q["page"])
        return rows[(page - 1) * n:page * n]


def pulls(*prs, **kw):
    get = Pulls(*prs)
    items = github.collect(get, repos={"acme/app": "DEMO"}, human="owner", agent_logins={}, live_branches={},
                           lookback_days=14, now=NOW, **kw)
    return {i.external_id: i for i in items}, get


def test_pr_body_only_when_enabled():
    items, get = pulls(pull())
    assert "body" not in items["acme/app#5"].to_payload() and len(get.urls) == 1
    items, _ = pulls(pull(), send_body=True)
    assert items["acme/app#5"].to_payload()["body"] == "## Summary\r\n\r\nUploads retry."
    items, _ = pulls(pull(body=None), send_body=True)
    assert items["acme/app#5"].to_payload()["body"] == ""


def test_an_open_pr_older_than_the_window_is_sent_with_its_body():
    prs = [pull(5), pull(2, IDLE), pull(3, IDLE, "closed"), pull(4, IDLE, "closed", merged_at=IDLE)]
    assert set(pulls(*prs)[0]) == {"acme/app#5"}  # without send_body the window decides, as before
    items, get = pulls(*prs, send_body=True)
    assert set(items) == {"acme/app#5", "acme/app#2"} and items["acme/app#2"].body
    assert len(get.urls) == 2  # one more listing per repo


def test_idle_open_prs_are_paged_and_never_sent_twice(monkeypatch):
    monkeypatch.setattr(github, "PER_PAGE", 2)
    prs = [pull(n, IDLE) for n in (1, 2, 3)] + [pull(8), pull(9)]
    get = Pulls(*prs)
    items = github.collect(get, repos={"acme/app": "DEMO"}, human="owner", agent_logins={}, live_branches={},
                           lookback_days=14, now=NOW, send_body=True)
    assert sorted(i.external_id for i in items) == [f"acme/app#{n}" for n in (1, 2, 3, 8, 9)]


def test_a_bad_idle_listing_fails_the_run():
    def get(url):
        return {"message": "no"} if "state=open" in url else []
    with pytest.raises(contract.SourceError, match="unexpected GitHub response"):
        github.collect(get, repos={"acme/app": "DEMO"}, human="owner", agent_logins={}, live_branches={},
                       lookback_days=14, now=NOW, send_body=True)


@pytest.mark.parametrize("body,sent", [
    ("Bumps lib from 1 to 2.\n<details>\n<summary>Release notes</summary>\n<h2>v2</h2>\n</details>\n\nMore.",
     "Bumps lib from 1 to 2.\n\n\nMore."),
    ("A.<details open>x<details>y</details>z</details>B.", "A.B."),
    ("<!-- Describe\nthe change -->\nAdds retries.", "Adds retries."),
    ("A. <details>never closed", "A. <details>never closed"),
    ("A. </details> B.", "A. </details> B."),
    (None, ""),
])
def test_pr_body_drops_what_github_folds_or_hides(body, sent):
    assert contract.pr_body(body) == sent


def test_a_long_pr_body_is_cut_after_the_folded_parts_go():
    body = "<details>" + "x" * BODY_MAX + "</details>Adds retries." + "y" * BODY_MAX
    sent = contract.pr_body(body)
    assert sent.startswith("Adds retries.") and len(sent) == BODY_MAX


def test_cli_github_sends_the_body_with_the_flag(tmp_path, capsys):
    cfg, sent = tmp_path / "g.toml", []

    def run(flag):
        cfg.write_text('[loopboard]\nurl = "https://lb.example.com"\ntoken_env = "LB"\n'
                       f'[github]\ntoken_env = "GH"\n{flag}[github.repos]\n"acme/app" = "DEMO"\n')
        return cli.main(["sync", "github", "--config", str(cfg)], env={"LB": "lb_x", "GH": "gh_x"}, now=NOW,
                        fetch_json=Pulls(pull()), post=lambda u, b, h: sent.append(json.loads(b)) or {"accepted": 1})

    assert run("") == 0 and "body" not in sent[0]["items"][0]
    assert run("send_body = true\n") == 0 and sent[1]["items"][0]["body"].endswith("Uploads retry.")
    assert run('send_body = "yes"\n') == 2 and "[github] send_body must be true or false" in capsys.readouterr().out
