"""The run report (docs/contract.md, `run.report`): what it says, and that sending it never changes the run."""
import json

import pytest

import test_asks
from loopboard_connectors import cli
from loopboard_connectors.contract import IngestRejected
from loopboard_connectors.runs import REASON_MAX, SKIPPED_MAX, Reporter, clean, every_minutes

URL = "https://lb.example.test/api/ingest/messages"
ENV = {"LB_TOKEN": "lb_secret", "LOOPBOARD_EVERY_MINUTES": "5"}


class Sent(list):
    def __call__(self, url, body, headers):
        self.append((url, json.loads(body), headers))
        return {}


def reporter(post, env=ENV):
    r = Reporter(env, post=post, sleep=lambda s: None)
    r.connect("https://lb.example.test/", "lb_secret")
    return r


def config(tmp_path):
    return str(test_asks.cfg(tmp_path, test_asks.write(tmp_path, {"asks": [test_asks.a()]})))


def test_the_message_names_no_source_and_carries_the_versioned_envelope():
    sent = Sent()
    r = reporter(sent)
    r.done(12)
    assert r.send()
    ((url, msg, headers),) = sent
    assert url == URL and headers["Authorization"] == "Bearer lb_secret"
    assert headers["User-Agent"].startswith("loopboard-connectors/")
    assert msg == {"contract": 1, "id": msg["id"], "type": "run.report",
                   "run": {"outcome": "good", "records": 12, "every_minutes": 5}}
    assert len(msg["id"]) == 32


def test_a_long_skip_list_is_cut_but_counted_and_secrets_are_masked():
    sent = Sent()
    r = reporter(sent)
    for n in range(80):
        r.skips.add(f"rec-{n}", f"token lb_secret in {'x' * 400}")
    r.done(5)
    r.send()
    run = sent[0][1]["run"]
    assert len(run["skipped"]) == SKIPPED_MAX and run["skipped_total"] == 80 and run["records"] == 5
    assert all(len(s["reason"]) <= REASON_MAX and "lb_secret" not in s["reason"] for s in run["skipped"])


def test_clean_is_one_line():
    assert clean("a\n  b\tc", 10) == "a b c" and clean("abcdef", 4) == "abc…"


@pytest.mark.parametrize("value,every", [("5", 5), ("", None), (None, None), ("0", None), ("x", None), ("99999", None)])
def test_every_minutes(value, every):
    assert every_minutes({} if value is None else {"LOOPBOARD_EVERY_MINUTES": value}) == every


@pytest.mark.parametrize("status,tries", [(404, 1), (401, 1), (503, 2), (0, 2)])
def test_a_report_that_does_not_arrive_leaves_the_run_alone(tmp_path, capsys, monkeypatch, status, tries):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = []

    def post(url, body, headers):
        calls.append(json.loads(body)["id"])
        raise IngestRejected(status, "x")
    code = cli.main(["sync", "asks", "--config", config(tmp_path)], env=ENV, post=test_asks.Poster(), report_post=post)
    out = capsys.readouterr()
    assert code == 0 and "error" not in json.loads(out.out)
    assert len(calls) == tries and len(set(calls)) == 1  # one id for every attempt
    assert out.err.strip().startswith("run report not sent") and "lb_secret" not in out.err


def test_a_dry_run_reports_nothing(tmp_path):
    sent = Sent()
    assert cli.main(["sync", "asks", "--config", config(tmp_path), "--dry-run"], env={}, report_post=sent) == 0
    assert sent == []


def test_a_crash_is_reported_and_still_raised(tmp_path, monkeypatch):
    monkeypatch.setattr("loopboard_connectors.asks.collect", lambda *a, **k: 1 / 0)
    sent = Sent()
    with pytest.raises(ZeroDivisionError):
        cli.main(["sync", "asks", "--config", config(tmp_path)], env=ENV, post=test_asks.Poster(), report_post=sent)
    assert sent[0][1]["run"]["outcome"] == "failed" and "ZeroDivisionError" in sent[0][1]["run"]["reason"]


@pytest.mark.parametrize("flag,run", [
    (["--failed", "the export step failed (exit 1)"], {"outcome": "failed", "reason": "the export step failed (exit 1)"}),
    (["--unchanged"], {"outcome": "good", "unchanged": True}), (["--off"], {"outcome": "off"})])
def test_the_report_command_speaks_for_a_connector_that_did_not_start(tmp_path, capsys, flag, run):
    sent = Sent()
    assert cli.main(["report", "asks", "--config", config(tmp_path), *flag], env=ENV, report_post=sent) == 0
    assert sent[0][1]["run"] == {**run, "every_minutes": 5}


def test_the_report_command_uses_the_issues_token(tmp_path):
    import test_github_issues
    sent = Sent()
    assert cli.main(["report", "github-issues", "--config", str(test_github_issues.cfg(tmp_path)), "--unchanged"],
                    env={"LB_TOKEN": "lb_prs", "LB_ISSUES_TOKEN": "lb_issues"}, report_post=sent) == 0
    assert sent[0][2]["Authorization"] == "Bearer lb_issues"


def test_the_report_command_says_when_it_could_not_send(tmp_path):
    def post(*a):
        raise IngestRejected(404, "x")
    assert cli.main(["report", "asks", "--config", config(tmp_path), "--unchanged"], env=ENV, report_post=post) == 3
