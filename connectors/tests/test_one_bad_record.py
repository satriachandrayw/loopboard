"""One bad record costs only itself, for every source: it is skipped and reported, and the others arrive. A failure of
the whole source still fails the run, and a run that skipped something never closes records as missing."""
import json

import pytest

import test_asks
import test_cli
import test_github
import test_github_issues
import test_hermes_threads_follow_ups as test_ht
import test_orca
import test_paperclip
import test_wiki
from loopboard_connectors import cli
from loopboard_connectors.contract import IngestRejected, SourceError
from loopboard_connectors.runs import PATH
from test_wiki import vault  # noqa: F401 - a fixture


class Board:
    """The Worker as a connector sees it: refuses a request holding a record in `refuse`, and keeps the reports."""

    def __init__(self, refuse=()):
        self.refuse, self.ids, self.bodies, self.reports = set(refuse), [], [], []

    def ingest(self, url, body, headers):
        body = json.loads(body)
        rows = [i["external_id"] for i in body["items"]] + [c["project_key"] for c in body.get("contexts") or ()]
        if bad := self.refuse & set(rows):
            raise IngestRejected(422, "x", f"title: not accepted ({sorted(bad)[0]})")
        self.bodies.append(body)
        self.ids += rows
        return {"accepted": len(body["items"]), "contexts": len(body.get("contexts") or ())}

    def report(self, url, body, headers):
        assert url.endswith(PATH)
        self.reports.append(json.loads(body))
        return {}


# --- every source: its config, a run with one unreadable record, and the ids of the others ---

def _kanban(tmp_path, bad):
    listed = json.loads((test_cli.FIX / "list.json").read_text())
    if bad:
        listed[0]["status"] = "no such status"

    def run_cli(argv):
        from loopboard_connectors import kanban
        return json.dumps(listed) if "list" in argv else kanban.replay_runner(test_cli.FIX)(argv)
    return ["kanban", test_cli.cfg(tmp_path)], dict(run_cli=run_cli), str(listed[0]["id"])


def _orca(tmp_path, bad):
    items = [test_orca.raw(number=n) for n in (1, 2, 3)]
    if bad:
        items[1]["status"] = "no such status"

    def run_cli(argv):
        assert argv[1:4] == ["bot", "item", "list"], argv
        return json.dumps({"ok": True, "result": {"items": items, "nextCursor": None}})
    return ["orca", test_cli.orca_cfg(tmp_path)], dict(run_cli=run_cli, now=test_cli.ORCA_NOW), "helper#2"


def _github(tmp_path, bad):
    def fetch(url):
        out = test_github.fake_fetch(url)
        if bad and "/pulls?" in url:
            next(p for p in out if p["number"] == 2)["head"] = None
        return out
    return ["github", test_github.cfg(tmp_path)], dict(fetch_json=fetch, now=test_github.NOW), "owner/app#2"


def _github_issues(tmp_path, bad):
    page = json.loads((test_github_issues.FIX / "open-1.json").read_text())
    node = page["data"]["repository"]["issues"]["nodes"][0]
    if bad:
        del node["state"]
    return (["github-issues", test_github_issues.cfg(tmp_path)],
            dict(graphql=test_github_issues.Replay({"open-1": page}), now=test_github_issues.NOW),
            f"acme/app#{node['number']}")


def _paperclip(tmp_path, bad):
    rows = [test_paperclip.created(n) for n in (1, 2, 3)]
    if bad:
        rows[1]["details"]["status"] = "no such status"
    return (["paperclip", test_paperclip.cfg(tmp_path)],
            dict(paperclip_get=test_paperclip.Recorder(activity=rows), now=test_paperclip.NOW), "OPS-2")


def _asks(tmp_path, bad):
    data = {"asks": [test_asks.a(code=f"D-{n}") for n in (1, 2, 3)]}
    if bad:
        data["asks"][1]["status"] = "maybe"
    return ["asks", test_asks.cfg(tmp_path, test_asks.write(tmp_path, data))], {}, "D-2"


def _hermes_threads(tmp_path, bad):
    signals = [test_ht.sig(f"background_lost:{n}") for n in "abc"]
    if bad:
        signals[1]["kind"] = "no such kind"
    test_ht.feed(tmp_path, signals)
    p = tmp_path / "config.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n[general]\nhuman = "owner"\n'
                 '[hermes_threads]\nsignals_file = "signals.json"\nstate_file = "state.json"\nproject_key = "DEMO"\n'
                 'consecutive_runs = 1\nstanding_task = "DEMO-7"\n')
    return ["hermes-threads", p], dict(now=test_ht.NOW), "background_lost:b"


def _wiki(tmp_path, bad):
    root = tmp_path / "wiki"
    (root / "projects" / "Other.md").write_text(test_wiki.HUB)
    if bad:
        (root / "projects" / "Other.md").write_bytes(b"\xff\xfe not text")
    p = tmp_path / "wiki.toml"
    p.write_text(f'[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n[wiki]\npath = "{root}"\n'
                 '[wiki.projects]\nAcmeHub = "DEMO"\nOther = "OTHER"\n')
    return ["wiki", p], {}, "OTHER"


SOURCES = [_kanban, _orca, _github, _github_issues, _paperclip, _asks, _hermes_threads, _wiki]
ENV = {"LB_TOKEN": "lb_x", "LB_ISSUES_TOKEN": "lb_y", "GH_TOKEN": "gh_x", "PAPERCLIP_READ_KEY": "pcp_x",
       "LOOPBOARD_EVERY_MINUTES": "15"}
by_source = pytest.mark.parametrize("source", SOURCES, ids=lambda f: f.__name__.strip("_"))


def sync(source, tmp_path, *, bad=False, board=None, **over):
    board = board or Board()
    (name, config), kw, bad_id = source(tmp_path, bad)
    code = cli.main(["sync", name, "--config", str(config)], env=ENV, post=board.ingest, report_post=board.report,
                    **(kw | over))
    return code, board, bad_id


@by_source
def test_an_unreadable_record_is_skipped_and_reported_and_the_others_arrive(source, tmp_path, vault, capsys):  # noqa: F811
    code, whole, bad_id = sync(source, tmp_path)
    assert code == 0 and bad_id in whole.ids and len(set(whole.ids)) > 1
    assert whole.reports[0]["run"]["outcome"] == "good"

    (tmp_path / "state.json").unlink(missing_ok=True)
    code, board, _ = sync(source, tmp_path, bad=True)
    assert code == 0 and set(board.ids) == set(whole.ids) - {bad_id}
    (msg,) = board.reports
    assert (msg["contract"], msg["type"]) == (1, "run.report")
    run = msg["run"]
    assert run["outcome"] == "partly_good" and run["every_minutes"] == 15 and run["skipped_total"] == 1
    assert [s["id"] for s in run["skipped"]] == [bad_id] and 0 < len(run["skipped"][0]["reason"]) <= 200
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["skipped"] == 1


@by_source
def test_a_record_the_server_refuses_is_skipped_and_reported_and_the_others_arrive(source, tmp_path, vault):  # noqa: F811
    _, whole, bad_id = sync(source, tmp_path)
    (tmp_path / "state.json").unlink(missing_ok=True)
    code, board, _ = sync(source, tmp_path, board=Board(refuse=[bad_id]))
    assert code == 0 and set(board.ids) == set(whole.ids) - {bad_id}
    run = board.reports[0]["run"]
    assert run["outcome"] == "partly_good" and [s["id"] for s in run["skipped"]] == [bad_id]
    assert run["skipped"][0]["reason"] == f"refused by Loopboard: title: not accepted ({bad_id})"
    assert run["records"] == whole.reports[0]["run"]["records"] - 1


@by_source
def test_a_board_that_refuses_the_login_fails_the_run(source, tmp_path, vault):  # noqa: F811
    board = Board()

    def refused(*a):
        raise IngestRejected(401, "x")
    board.ingest = refused
    code, board, _ = sync(source, tmp_path, board=board)
    assert code == 3 and board.reports[0]["run"] == {"outcome": "failed", "reason": "ingest rejected (HTTP 401)",
                                                     "every_minutes": 15}


def _down(*a, **kw):
    raise SourceError("the source is down")


@pytest.mark.parametrize("source,over", [
    (_kanban, dict(run_cli=_down)), (_orca, dict(run_cli=_down)), (_github, dict(fetch_json=_down)),
    (_github_issues, dict(graphql=_down)), (_paperclip, dict(paperclip_get=_down))], ids=lambda x: getattr(x, "__name__", ""))
def test_a_source_that_is_down_fails_the_run(source, over, tmp_path):
    code, board, _ = sync(source, tmp_path, **over)
    assert code == 1 and board.ids == []
    assert board.reports[0]["run"] == {"outcome": "failed", "reason": "the source is down", "every_minutes": 15}


@pytest.mark.parametrize("source,name", [(_asks, "asks.json"), (_hermes_threads, "signals.json")])
def test_a_file_that_cannot_be_read_fails_the_run(source, name, tmp_path):
    (_, config), kw, _ = source(tmp_path, False)
    (tmp_path / name).write_text("{")
    board = Board()
    connector = "asks" if source is _asks else "hermes-threads"
    assert cli.main(["sync", connector, "--config", str(config)], env=ENV, post=board.ingest,
                    report_post=board.report, **kw) == 1
    assert board.ids == [] and board.reports[0]["run"]["outcome"] == "failed"


# --- 25 Dec: a finished worker Orca no longer had ended every Orca run ---

def test_a_worker_missing_at_the_source_does_not_stop_the_orca_run(monkeypatch, tmp_path):
    items = [test_orca.raw(number=1, status="in_progress",
                           links=[test_orca.dispatch("ctx_gone"), test_orca.dispatch("ctx_here")]),
             test_orca.raw(number=2)]
    run_cli = test_orca.orca_process(monkeypatch, items, {"ctx_gone": test_orca.GONE, "ctx_here": "repo-1"})
    board = Board()
    code = cli.main(["sync", "orca", "--config", str(test_cli.orca_cfg(tmp_path, "send_beat = true\n"))], env=ENV,
                    post=board.ingest, report_post=board.report, run_cli=run_cli, now=test_cli.ORCA_NOW)
    assert code == 0 and {"helper#1", "helper#1/ctx_here", "helper#2"} <= set(board.ids)
    run = board.reports[0]["run"]
    assert run["outcome"] == "partly_good"
    assert run["skipped"] == [{"id": "worker ctx_gone", "reason": "Orca no longer has this worker"}]


# --- a run that skipped something closes nothing ---

def test_a_feed_with_a_skipped_signal_sends_no_closing_list(tmp_path):
    _, whole, _ = sync(_hermes_threads, tmp_path)
    assert "still_open" in whole.bodies[-1]
    for kw in (dict(bad=True), dict(board=Board(refuse=["background_lost:b"]))):
        (tmp_path / "state.json").unlink(missing_ok=True)
        _, board, _ = sync(_hermes_threads, tmp_path, **kw)
        assert board.bodies and not any("still_open" in b for b in board.bodies)


def test_an_approval_is_not_closed_by_a_run_that_skipped_a_record():
    from loopboard_connectors.runs import Skips
    gone = {"company_id": test_paperclip.C, "title": "Old", "last_activity_at": test_paperclip.NOW - 60}
    state = lambda: {"approvals": {"gone-1": dict(gone)}}  # noqa: E731
    closed = test_paperclip.collect(test_paperclip.Recorder(activity=[]), state=state(), skips=Skips())
    assert test_paperclip.by_id(closed)["approval:gone-1"].status_category == "done"
    rows = [test_paperclip.created(1, status="no such status")]
    kept = test_paperclip.collect(test_paperclip.Recorder(activity=rows), state=state(), skips=Skips())
    assert "approval:gone-1" not in test_paperclip.by_id(kept) and "gone-1" in kept.state["approvals"]


# --- the client: finding the refused record ---

def test_one_refused_record_among_250_costs_only_itself(tmp_path):
    data = {"asks": [test_asks.a(code=f"D-{n}") for n in range(1, 251)]}
    config = test_asks.cfg(tmp_path, test_asks.write(tmp_path, data))
    board = Board(refuse=["D-137"])
    assert cli.main(["sync", "asks", "--config", str(config)], env=ENV, post=board.ingest,
                    report_post=board.report) == 0
    assert board.ids == [f"D-{n}" for n in range(1, 251) if n != 137]  # in order, each once


def test_a_board_that_refuses_everything_fails_the_run_after_a_few_requests(tmp_path):
    data = {"asks": [test_asks.a(code=f"D-{n}") for n in range(1, 251)]}
    config = test_asks.cfg(tmp_path, test_asks.write(tmp_path, data))
    board, calls = Board(), []

    def refuse(*a):
        calls.append(1)
        raise IngestRejected(422, "x", "items: Extra inputs are not permitted")
    assert cli.main(["sync", "asks", "--config", str(config)], env=ENV, post=refuse, report_post=board.report) == 3
    assert len(calls) < 60 and board.reports[0]["run"]["outcome"] == "failed"
