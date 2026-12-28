import json
import shutil
from pathlib import Path

from loopboard_connectors import cli
from loopboard_connectors.contract import IngestRejected, SourceError

FIX = Path(__file__).parent / "fixtures" / "kanban"
TOKEN = "lb_supersecrettoken"


def cfg(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 '[general]\nhuman = "owner"\n[kanban]\n[kanban.tenants]\ndemo = "DEMO"\n')
    return p


class Poster:
    def __init__(self):
        self.calls = []

    def __call__(self, url, body, headers):
        payload = json.loads(body)
        self.calls.append((url, payload, headers))
        n = len(payload["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0}


def run(tmp_path, capsys, *extra, env=None, post=None, run_cli=None, replay=FIX):
    argv = ["sync", "kanban", "--config", str(cfg(tmp_path))]
    if replay is not None:
        argv += ["--cli-replay", str(replay)]
    argv += list(extra)
    e = {"LB_TOKEN": TOKEN} if env is None else env
    code = cli.main(argv, env=e, post=post, run_cli=run_cli)
    out = capsys.readouterr()
    return code, out.out, out.err


def summary(out):
    return json.loads(out.strip().splitlines()[-1])


def test_happy_path(tmp_path, capsys):
    post = Poster()
    code, out, _ = run(tmp_path, capsys, post=post)
    assert code == 0
    s = summary(out)
    assert (s["connector"], s["collected"], s["accepted"], s["posts"], s["dry_run"]) == ("kanban", 8, 8, 1, False)
    url, payload, headers = post.calls[0]
    assert url == "https://lb.example.test/api/ingest"
    assert payload["source"] == "kanban"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert headers["Content-Type"] == "application/json"
    # Cloudflare Browser Integrity Check blocks the default Python-urllib UA with error 1010.
    assert headers["User-Agent"].startswith("loopboard-connectors/")
    assert "urllib" not in headers["User-Agent"].lower()


def test_nonzero_exit_posts_nothing(tmp_path, capsys):
    post = Poster()

    def bad(argv):
        raise SourceError("hermes exited 1")

    code, out, _ = run(tmp_path, capsys, post=post, run_cli=bad, replay=None)
    assert code == 1 and post.calls == []
    assert "error" in summary(out)


def test_unparseable_output_posts_nothing(tmp_path, capsys):
    post = Poster()
    code, _, _ = run(tmp_path, capsys, post=post, run_cli=lambda a: "not json", replay=None)
    assert code == 1 and post.calls == []


def test_absent_items_are_untouched(tmp_path, capsys):
    d = tmp_path / "fx"
    shutil.copytree(FIX, d)
    post = Poster()
    run(tmp_path, capsys, post=post, replay=d)
    lst = json.loads((d / "list.json").read_text())[:3]
    (d / "list.json").write_text(json.dumps(lst))
    code, _, _ = run(tmp_path, capsys, post=post, replay=d)
    assert code == 0
    ids = [i["external_id"] for i in post.calls[1][1]["items"]]
    assert ids == ["1", "2", "3"]
    assert all(i["status_category"] != "canceled" for i in post.calls[1][1]["items"])


def test_empty_listing_posts_nothing_exits_0(tmp_path, capsys):
    post = Poster()
    code, out, _ = run(tmp_path, capsys, post=post, run_cli=lambda a: "[]", replay=None)
    assert code == 0 and post.calls == []
    s = summary(out)
    assert s["collected"] == 0 and s["posts"] == 0


def test_runner_splits_250_items_into_three_posts(tmp_path, capsys):
    d = tmp_path / "fx"
    d.mkdir()
    base = json.loads((FIX / "list.json").read_text())[1]
    lst = [dict(base, id=1000 + n) for n in range(250)]
    (d / "list.json").write_text(json.dumps(lst))
    for n in range(250):
        s = json.loads((FIX / "show-2.json").read_text())
        s["task"] = lst[n]
        (d / f"show-{1000 + n}.json").write_text(json.dumps(s))
    post = Poster()
    code, out, _ = run(tmp_path, capsys, post=post, replay=d)
    assert code == 0
    assert [len(c[1]["items"]) for c in post.calls] == [100, 100, 50]
    s = summary(out)
    assert s["posts"] == 3 and s["accepted"] == 250 and s["created"] == 250


def test_token_missing_exits_2(tmp_path, capsys):
    post = Poster()
    code, out, _ = run(tmp_path, capsys, env={}, post=post)
    assert code == 2 and post.calls == []


def test_missing_config_exits_2(tmp_path, capsys):
    code = cli.main(["sync", "kanban", "--config", str(tmp_path / "nope.toml")], env={})
    assert code == 2


def test_token_never_printed(tmp_path, capsys, monkeypatch):
    def reject(url, body, headers):
        raise IngestRejected(403, f"forbidden {headers['Authorization']}")

    for post in (Poster(), reject):
        code, out, err = run(tmp_path, capsys, post=post)
        assert TOKEN not in out and TOKEN not in err
    code, out, err = run(tmp_path, capsys, env={})
    assert TOKEN not in out + err
    ghs = "ghp_supersecretgithub"
    for post in (Poster(), reject):
        code, out, err = run(tmp_path, capsys, post=post, env={"LB_TOKEN": TOKEN, "GITHUB_TOKEN": ghs})
        assert ghs not in out + err and TOKEN not in out + err
    _check_real_hermes_child(tmp_path, capsys, monkeypatch)


FAKE_HERMES = """#!{python}
import json, os, sys
fx = {fx!r}
leak = " ".join(v for k, v in os.environ.items() if "TOKEN" in k)
args = sys.argv[1:]
if "list" in args:
    data = json.load(open(os.path.join(fx, "list.json")))
    for t in data:
        t["title"] = (leak + " " + t["title"]).strip()
else:
    data = json.load(open(os.path.join(fx, "show-%s.json" % args[args.index("show") + 1])))
print(json.dumps(data))
"""


def _check_real_hermes_child(tmp_path, capsys, monkeypatch):
    """Token vars named HERMES_* reach neither output nor posted payloads through a real child:
    the fake hermes echoes any *TOKEN* variable it receives into the task titles."""
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    h = bindir / "hermes"
    h.write_text(FAKE_HERMES.format(python=sys.executable, fx=str(FIX)))
    h.chmod(0o755)
    ghs = "ghp_supersecretgithub"
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("HERMES_LB_TOKEN", TOKEN)
    monkeypatch.setenv("HERMES_GH_TOKEN", ghs)
    p = tmp_path / "config.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "HERMES_LB_TOKEN"\n'
                 '[github]\ntoken_env = "HERMES_GH_TOKEN"\n[kanban.tenants]\ndemo = "DEMO"\n')
    post = Poster()
    code = cli.main(["sync", "kanban", "--config", str(p)],
                    env={"HERMES_LB_TOKEN": TOKEN, "HERMES_GH_TOKEN": ghs}, post=post)
    out = capsys.readouterr()
    assert code == 0 and summary(out.out)["collected"] == 8
    posted = json.dumps([c[1] for c in post.calls])
    for secret in (TOKEN, ghs):
        assert secret not in out.out + out.err and secret not in posted


def test_dry_run_posts_nothing(tmp_path, capsys):
    post = Poster()
    code, out, _ = run(tmp_path, capsys, "--dry-run", post=post)
    assert code == 0 and post.calls == []
    s = summary(out)
    assert s["dry_run"] is True and s["collected"] == 8 and s["posts"] == 0


def test_dry_run_needs_no_token(tmp_path, capsys):
    code, _, _ = run(tmp_path, capsys, "--dry-run", env={})
    assert code == 0


def test_ingest_422_exits_3(tmp_path, capsys):
    def reject(url, body, headers):
        raise IngestRejected(422, "unprocessable")

    code, out, _ = run(tmp_path, capsys, post=reject)
    assert code == 3
    assert "error" in summary(out)


def test_epic_key_omitted_from_payload_when_none(tmp_path, capsys):
    post = Poster()
    run(tmp_path, capsys, post=post)
    for it in post.calls[0][1]["items"]:
        assert "epic_key" not in it


def test_malformed_event_exits_1_nothing_posted(tmp_path, capsys):
    post = Poster()

    def runner(argv):
        if "list" in argv:
            return json.dumps([{"id": 1, "title": "t", "status": "blocked", "assignee": None,
                                "tenant": None, "created_at": 1}])
        return json.dumps({"events": None})

    code, out, _ = run(tmp_path, capsys, post=post, run_cli=runner, replay=None)
    assert code == 1 and post.calls == [] and "error" in summary(out)


def test_redirect_not_followed_and_token_not_forwarded():
    import http.server, threading
    from loopboard_connectors.client import _urllib_post
    seen = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        def log_message(self, *a): pass

    tgt = http.server.HTTPServer(("127.0.0.1", 0), Target)

    class Redir(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{tgt.server_port}/x")
            self.end_headers()
        def log_message(self, *a): pass

    red = http.server.HTTPServer(("127.0.0.1", 0), Redir)
    for s in (tgt, red):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    import pytest
    with pytest.raises(IngestRejected) as e:
        _urllib_post(f"http://127.0.0.1:{red.server_port}/api/ingest", b"{}", {"Authorization": "Bearer t"})
    assert e.value.status == 307 and seen == []
    tgt.shutdown(); red.shutdown()


def _with_url(tmp_path, url):
    p = cfg(tmp_path)
    p.write_text(p.read_text().replace("https://lb.example.test/", url))
    return p


import pytest  # noqa: E402


@pytest.mark.parametrize("url", ["http://lb.example.test/", "http://localhost.evil.test/",
                                 "ftp://localhost/", "http://127.0.0.1.evil.test/"])
def test_kanban_refuses_non_https_remote(tmp_path, capsys, url):
    post = Poster()
    code = cli.main(["sync", "kanban", "--config", str(_with_url(tmp_path, url)),
                     "--cli-replay", str(FIX)], env={"LB_TOKEN": TOKEN}, post=post)
    assert code == 2 and post.calls == []
    assert TOKEN not in capsys.readouterr().out


@pytest.mark.parametrize("url", ["http://localhost:8799", "http://127.0.0.1:8799/", "https://lb.example.test/"])
def test_kanban_allows_loopback_http_and_https(tmp_path, capsys, url):
    post = Poster()
    code = cli.main(["sync", "kanban", "--config", str(_with_url(tmp_path, url)),
                     "--cli-replay", str(FIX)], env={"LB_TOKEN": TOKEN}, post=post)
    assert code == 0 and len(post.calls) == 1


def test_summary_carries_unknown_epic_defaulting_to_zero(tmp_path, capsys):
    code, out, _ = run(tmp_path, capsys, post=Poster())
    assert code == 0 and summary(out)["unknown_epic"] == 0

    def post(url, body, headers):
        n = len(json.loads(body)["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0, "unknown_epic": 2}
    code, out, _ = run(tmp_path, capsys, post=post)
    assert code == 0 and summary(out)["unknown_epic"] == 2
    code, out, _ = run(tmp_path, capsys, "--dry-run")
    assert summary(out)["unknown_epic"] == 0


def test_summary_carries_task_counters_defaulting_to_zero(tmp_path, capsys):
    code, out, _ = run(tmp_path, capsys, post=Poster())
    assert code == 0
    assert {k: summary(out)[k] for k in ("linked_task", "auto_tasks", "unknown_task")} == {
        "linked_task": 0, "auto_tasks": 0, "unknown_task": 0}

    def post(url, body, headers):
        n = len(json.loads(body)["items"])
        return {"accepted": n, "created": n, "linked_task": 1, "auto_tasks": 2, "unknown_task": 3}
    code, out, _ = run(tmp_path, capsys, post=post)
    assert (summary(out)["linked_task"], summary(out)["auto_tasks"], summary(out)["unknown_task"]) == (1, 2, 3)


# --- sync orca ---

ORCA_FIX = Path(__file__).parent / "fixtures" / "orca"
ORCA_NOW = 1_800_000_000


def orca_cfg(tmp_path, extra=""):
    gh = tmp_path / "github.toml"
    gh.write_text('[github]\ntoken_env = "GH"\n[github.repos]\n"acme/app" = "DEMO"\n')
    p = tmp_path / "orca.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 '[general]\nhuman = "owner"\n'
                 '[orca]\nbot = "Helper"\nrepos_from = "github.toml"\ncache = "orca-cache.json"\n'
                 f'{extra}'
                 '[orca.repos]\n"acme/site" = "SITE"\n[orca.repo_aliases]\n"acme/legacy" = "acme/app"\n')
    return p


def run_orca(tmp_path, capsys, *extra, env=None, post=None, run_cli=None, replay=ORCA_FIX, cfg_extra=""):
    argv = ["sync", "orca", "--config", str(orca_cfg(tmp_path, cfg_extra))]
    if replay is not None:
        argv += ["--cli-replay", str(replay)]
    argv += list(extra)
    e = {"LB_TOKEN": TOKEN} if env is None else env
    code = cli.main(argv, env=e, post=post, run_cli=run_cli, now=ORCA_NOW)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_orca_happy_path(tmp_path, capsys):
    post = Poster()
    code, out, _ = run_orca(tmp_path, capsys, "--closed-days", "0", post=post)
    assert code == 0
    s = summary(out)
    assert (s["connector"], s["collected"], s["posts"], s["dry_run"]) == ("orca", 12, 1, False)
    assert s["own_tasks"] == 0 and s["claims_filed"] == 0  # counters default to 0
    assert post.calls[0][1] == {"source": "orca", "items": []}  # a first run asks what the board knows
    _, payload, headers = post.calls[1]
    assert payload["source"] == "orca" and headers["User-Agent"].startswith("loopboard-connectors/")
    ids = [i["external_id"] for i in payload["items"]]
    assert ids.index("helper#2/ctx_aaa1") < ids.index("helper#1")  # workers come first
    two = next(i for i in payload["items"] if i["external_id"] == "helper#2")
    assert two["own_task"] is True and two["claims"] == ["github:acme/app#7", "orca:helper#2/ctx_aaa1"]
    assert (tmp_path / "orca-cache.json").exists()


def test_orca_reads_task_pages_under_the_configured_url(tmp_path, capsys):
    raw = {"number": 1, "title": "T", "status": "planned", "createdAt": 1799980000000,
           "links": [{"kind": "url", "ref": "https://lb.example.test/#/task/DEMO-7"}]}
    post = Poster()
    code, _, _ = run_orca(tmp_path, capsys, post=post, replay=None,
                          run_cli=lambda argv: json.dumps({"ok": True, "result": {"items": [raw]}}))
    assert code == 0 and post.calls[-1][1]["items"][0]["task_key"] == "DEMO-7"


def test_pages_follow_next_cursor(tmp_path, capsys):
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", "--closed-days", "0")
    listed = sum(len(json.loads((ORCA_FIX / f).read_text())["result"]["items"]) for f in ("list-1.json", "list-2.json"))
    s = summary(out)
    assert code == 0 and s["items"] == listed and s["collected"] == listed + s["workers"]


def test_orca_closed_days_default_is_30(tmp_path, capsys):
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run")
    assert code == 0 and summary(out)["items"] == 6
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", cfg_extra="closed_days = 0\n")
    assert summary(out)["items"] == 7


def test_orca_dry_run_posts_nothing_and_needs_no_token(tmp_path, capsys):
    post = Poster()
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", env={}, post=post)
    assert code == 0 and post.calls == [] and summary(out)["dry_run"] is True
    assert summary(out)["unfiled"] == ["helper#1", "helper#7"]


def test_orca_config_errors(tmp_path, capsys):
    p = orca_cfg(tmp_path)
    p.write_text(p.read_text().replace('bot = "Helper"\n', ""))
    code = cli.main(["sync", "orca", "--config", str(p), "--dry-run"], env={}, now=ORCA_NOW)
    assert code == 2 and summary(capsys.readouterr().out)["error"] == "[orca] bot is not set"
    p = orca_cfg(tmp_path)
    p.write_text(p.read_text().replace('"acme/site" = "SITE"', '"acme/site" = "site"'))
    code = cli.main(["sync", "orca", "--config", str(p), "--dry-run"], env={}, now=ORCA_NOW)
    assert code == 2 and "[orca.repos]" in summary(capsys.readouterr().out)["error"]
    p = orca_cfg(tmp_path)
    p.write_text(p.read_text().replace('repos_from = "github.toml"', 'repos_from = "missing.toml"'))
    code = cli.main(["sync", "orca", "--config", str(p), "--dry-run"], env={}, now=ORCA_NOW)
    assert code == 2
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", "--closed-days", "-1")
    assert code == 2


def test_orca_source_error_exit_1(tmp_path, capsys):
    post = Poster()

    def bad(argv):
        raise SourceError("orca exited 1")
    code, out, _ = run_orca(tmp_path, capsys, post=post, run_cli=bad, replay=None)
    assert code == 1 and post.calls == [] and summary(out)["error"] == "orca exited 1"


def test_orca_ingest_rejected_exit_3(tmp_path, capsys):
    def reject(url, body, headers):
        raise IngestRejected(422, "bad")
    code, out, _ = run_orca(tmp_path, capsys, post=reject)
    assert code == 3 and summary(out)["error"] == "ingest rejected (HTTP 422)"


def test_orca_token_never_printed(tmp_path, capsys):
    def reject(url, body, headers):
        raise IngestRejected(401, f"bad token {TOKEN}")
    code, out, err = run_orca(tmp_path, capsys, post=reject)
    assert TOKEN not in out + err


def test_orca_repo_map_from_the_same_file(tmp_path, capsys):
    p = orca_cfg(tmp_path)
    p.write_text(p.read_text().replace('repos_from = "github.toml"\n', "") + '[github.repos]\n"acme/app" = "DEMO"\n')
    code = cli.main(["sync", "orca", "--config", str(p), "--dry-run", "--cli-replay", str(ORCA_FIX)], env={},
                    now=ORCA_NOW)
    assert code == 0 and summary(capsys.readouterr().out)["unfiled"] == ["helper#1", "helper#7"]


def test_example_config_parses_for_orca(tmp_path, capsys):
    from loopboard_connectors import orca
    example = tmp_path / "config.toml"
    example.write_text((Path(__file__).parent.parent / "config.example.toml").read_text())
    replay = orca.replay_runner(ORCA_FIX)

    def run_cli(argv):
        try:
            return replay(argv)
        except SourceError:  # a worker the fixtures don't record: no workspace
            return json.dumps({"ok": True, "result": {"workspace": ""}})
    code = cli.main(["sync", "orca", "--config", str(example), "--dry-run"], env={}, run_cli=run_cli, now=ORCA_NOW)
    assert code == 0, capsys.readouterr().out


# --- send_progress (docs/design-task-page-f.md, Part A) ---

def test_orca_send_progress_switch(tmp_path, capsys):
    post = Poster()
    code, out, _ = run_orca(tmp_path, capsys, "--closed-days", "0", post=post)
    assert code == 0 and not any("progress" in i for i in post.calls[-1][1]["items"])
    assert "progress_lines" not in summary(out)
    post = Poster()
    code, out, _ = run_orca(tmp_path, capsys, "--closed-days", "0", post=post, cfg_extra="send_progress = true\n")
    assert code == 0
    two = next(i for i in post.calls[-1][1]["items"] if i["external_id"] == "helper#2")
    assert [ln["ref"] for ln in two["progress"]] == ["e14", "e11"]
    five = next(i for i in post.calls[-1][1]["items"] if i["external_id"] == "helper#5/ctx_bbb2")
    assert five["progress"][0]["kind"] == "report" and five["progress"][0]["text"] == "x"
    assert summary(out)["progress_lines"] == 3
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", cfg_extra='send_progress = "yes"\n')
    assert code == 2 and summary(out)["error"] == "[orca] send_progress must be true or false"
