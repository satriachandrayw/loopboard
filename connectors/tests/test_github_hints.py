"""Filing hints: the PR's branch and the issue numbers its body closes, only with `filing_hints`
(docs/design-auto-filing.md)."""
import json
from pathlib import Path

from loopboard_connectors import cli, github

FIX = Path(__file__).parent / "fixtures" / "github"
NOW = 1794556800  # 2026-11-12T08:00:00Z
AGENTS = {"builder-bot": "builder"}


def fake_fetch(url):
    if "/pulls?" in url:
        return json.loads((FIX / "pulls.json").read_text())
    if "/check-runs" in url:
        sha = url.split("/commits/")[1].split("/")[0]
        return json.loads((FIX / f"checks-{sha}.json").read_text())
    if "/reviews" in url:
        n = url.split("/pulls/")[1].split("/")[0]
        p = FIX / f"reviews-{n}.json"
        return json.loads(p.read_text()) if p.exists() else []
    raise AssertionError(url)

PR = {"number": 51, "title": "ERP screens keep header and filters", "state": "open", "draft": True,
      "user": {"login": "builder-bot"}, "html_url": "https://github.com/owner/app/pull/51",
      "updated_at": "2026-11-12T07:00:00Z", "merged_at": None, "head": {"ref": "perf/erp-loading", "sha": "x"},
      "base": {"ref": "main"},
      "body": "Closes #12, fixes owner/app#13 and resolves #14.\nSee #99 (not closed). close #15\nFixed #16"}


def mapped(pr=PR, hints=True):
    return github.map_pr(pr, checks=[], reviews=[], project_key="DEMO", human="owner", agent_logins=AGENTS,
                         live_branches=[], filing_hints=hints)


def test_hints_sent_when_enabled():
    i = mapped()
    assert i.branch == "perf/erp-loading"
    assert i.closes == [12, 13, 14, 15, 16]
    p = i.to_payload()
    assert p["branch"] == "perf/erp-loading" and p["closes"] == [12, 13, 14, 15, 16]
    assert "body" not in p and "Closes" not in json.dumps(p)  # only the numbers leave the connector


def test_hints_omitted_by_default():
    i = github.map_pr(PR, checks=[], reviews=[], project_key="DEMO", human="owner", agent_logins=AGENTS,
                      live_branches=[])
    p = i.to_payload()
    assert "branch" not in p and "closes" not in p


def test_other_repo_and_empty_body():
    pr = dict(PR, body="Closes other/repo#12 and closes #7", head={"ref": "x" * 300, "sha": "x"})
    i = mapped(pr)
    assert i.closes == [7] and i.branch is None  # an over-long branch is not sent
    i = mapped(dict(PR, body=None))
    assert i.closes is None and "closes" not in i.to_payload()


def test_closes_capped_at_20():
    body = " ".join(f"closes #{n}" for n in range(1, 40))
    assert mapped(dict(PR, body=body)).closes == list(range(1, 21))


def test_cli_reads_filing_hints(tmp_path, capsys, monkeypatch):
    cfg = tmp_path / "c.toml"
    cfg.write_text('[loopboard]\nurl = "https://lb.example"\ntoken_env = "LB"\n[github]\ntoken_env = "GH"\n'
                   'filing_hints = true\n[github.repos]\n"owner/app" = "DEMO"\n')
    seen = {}
    real = github.collect

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(github, "collect", spy)
    rc = cli.main(["sync", "github", "--config", str(cfg), "--dry-run"], env={"GH": "g"}, fetch_json=fake_fetch,
                  now=NOW)
    assert rc == 0 and seen["filing_hints"] is True
    cfg.write_text(cfg.read_text().replace("filing_hints = true", 'filing_hints = "yes"'))
    assert cli.main(["sync", "github", "--config", str(cfg), "--dry-run"], env={"GH": "g"}, fetch_json=fake_fetch,
                    now=NOW) == 2
