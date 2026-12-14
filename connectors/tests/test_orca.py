import json
import subprocess
from pathlib import Path

import pytest

from loopboard_connectors import orca
from loopboard_connectors.contract import SourceError

FIX = Path(__file__).parent / "fixtures" / "orca"
NOW = 1_800_000_000
REPOS = {"acme/app": "DEMO", "acme/site": "SITE"}
ALIASES = {"acme/legacy": "acme/app"}


def raw(**over):
    d = {"number": 9, "title": "T", "description": "", "doneMeans": None, "status": "planned", "question": None,
         "wait": None, "links": [], "lastActivityAt": 1799990000000, "createdAt": 1799980000000,
         "updatedAt": 1799990000000, "closedAt": None}
    d.update(over)
    return d


def dispatch(ref="ctx_a", state="working", agent="claude", title="Build it", started=1799991000000, **over):
    d = {"kind": "dispatch", "ref": ref, "latest": None, "title": title, "state": state, "agent": agent,
         "startedAt": started, "settledAt": None, "report": None}
    d.update(over)
    return d


def mapped(r, project="DEMO", workers=()):
    return orca.map_item(r, prefix="helper", human="owner", project=project, worker_ids=list(workers))


def collect(tmp_path=None, closed_days=0, run_cli=None, git_remote=None):
    cache = (tmp_path / "cache.json") if tmp_path else None
    return orca.collect(run_cli or orca.replay_runner(FIX), cli="orca", bot="Helper", prefix="helper",
                        human="owner", repos=REPOS, aliases=ALIASES, cache=cache, closed_days=closed_days,
                        now=NOW, git_remote=git_remote or (lambda path: None))


def by_id(items):
    return {i.external_id: i for i in items}


# --- mapping ---

@pytest.mark.parametrize("status,cat,waiting,reason", [
    ("planned", "todo", "agent:helper", None), ("in_progress", "in_progress", "agent:claude", None),
    ("waiting", "in_progress", "source:orca", None), ("needs_you", "blocked", "human:owner", "needs_input"),
    ("done", "done", None, None), ("canceled", "canceled", None, None)])
def test_status_mapping(status, cat, waiting, reason):
    it = mapped(raw(status=status, links=[dispatch()]))
    assert (it.status_category, it.waiting_on, it.blocked_reason, it.raw_status) == (cat, waiting, reason, status)
    assert (it.source, it.external_id, it.owner, it.url, it.own_task) == ("orca", "helper#9", "agent:helper", None, True)


def test_in_progress_without_running_worker_waits_on_the_bot():
    it = mapped(raw(status="in_progress", links=[dispatch(state="completed")]))
    assert (it.waiting_on, it.next_step) == ("agent:helper", None)


def test_unknown_status_fails():
    with pytest.raises(SourceError, match="unknown status: paused"):
        mapped(raw(status="paused"))


def test_next_step_texts():
    assert mapped(raw(status="waiting", wait={"text": "w" * 300})).next_step == "w" * 200
    q = {"text": "Long text", "gist": "Gist", "decisions": [{"question": "First prompt?"}]}
    assert mapped(raw(status="needs_you", question=q)).next_step == "First prompt?"
    assert mapped(raw(status="needs_you", question={"text": "T", "gist": "Gist"})).next_step == "Gist"
    it = mapped(raw(status="in_progress", links=[dispatch(agent="claude", title="Build it")]))
    assert it.next_step == "Worker claude running: Build it"


def test_no_question_fields_are_sent():
    p = mapped(raw(status="needs_you", question={"text": "Q?", "decisions": [{"question": "Q?"}]})).to_payload()
    assert not {"question", "answer_how", "reply_code", "decision"} & p.keys()


def test_decision_codes_from_question_and_description():
    it = mapped(raw(question={"text": "Pick D-11 or D-12? (not XD-13, not D-14a)"},
                    description="Started by D-10. Again D-11."))
    assert it.decision_codes == ["D-11", "D-12", "D-10"]
    many = " ".join(f"D-{n}" for n in range(30))
    assert len(mapped(raw(description=many)).decision_codes) == 20
    assert mapped(raw()).decision_codes is None


def test_task_text():
    it = mapped(raw(description="  Why  ", doneMeans=" Merged "))
    assert (it.task_description, it.task_done_when) == ("Why", "Merged")
    it = mapped(raw(description="", doneMeans=None))
    assert (it.task_description, it.task_done_when) == (None, None)
    assert len(mapped(raw(description="x" * 3000, doneMeans="y" * 400)).task_description) == 2000


def test_title_key_prefix():
    it = mapped(raw(title="[DEMO-E2] x"))
    assert (it.epic_key, it.task_key, it.title) == ("DEMO-E2", None, "x")
    it = mapped(raw(title="[DEMO-4] y"))
    assert (it.epic_key, it.task_key, it.title) == (None, "DEMO-4", "y")


def test_last_activity_is_the_newest_stamp():
    assert mapped(raw(lastActivityAt=None, updatedAt=1799999000000)).last_activity_at == "2027-01-15T07:43:20Z"


def test_worker_states():
    def w(state, agent="claude"):
        return orca.map_worker(dispatch(state=state, agent=agent, settledAt=1799992000000), item=raw(),
                               prefix="helper", project="DEMO")
    assert (w("working").status_category, w("working").waiting_on) == ("in_progress", "agent:claude")
    assert (w("completed").status_category, w("completed").waiting_on) == ("done", None)
    assert w("failed").status_category == w("stopped").status_category == "canceled"
    odd = w("handed_off", agent="")
    assert (odd.status_category, odd.raw_status, odd.owner) == ("done", "handed_off", "agent:helper")
    assert (odd.external_id, odd.project_key, odd.title) == ("helper#9/ctx_a", "DEMO", "Build it")
    assert orca.map_worker(dispatch(title=None), item=raw(), prefix="helper", project="DEMO").title == "ctx_a"


# --- project ---

def test_project_from_prs_then_urls_then_workers():
    pr = raw(links=[{"kind": "pr", "ref": "acme/site#1"}, {"kind": "url", "ref": "https://github.com/acme/app/x"}])
    assert orca.project_for(pr, repos=REPOS, aliases={}, worker_repo=lambda d: "acme/app") == ("SITE", "pr")
    url = raw(links=[{"kind": "url", "ref": "https://github.com/acme/app/issues/3"}, dispatch()])
    assert orca.project_for(url, repos=REPOS, aliases={}, worker_repo=lambda d: "acme/site") == ("DEMO", "url")
    wk = raw(links=[dispatch(), {"kind": "pr", "ref": "other/x#1"}])
    assert orca.project_for(wk, repos=REPOS, aliases={}, worker_repo=lambda d: "acme/site") == ("SITE", "worker")
    assert orca.project_for(raw(), repos=REPOS, aliases={}, worker_repo=lambda d: None) == (None, None)


def test_repo_alias_applies_to_claims_and_project():
    r = raw(links=[{"kind": "pr", "ref": "acme/legacy#3"}])
    assert orca.project_for(r, repos=REPOS, aliases=ALIASES, worker_repo=lambda d: None) == ("DEMO", "pr")
    assert orca.pr_claims(r, aliases=ALIASES) == ["github:acme/app#3"]


def test_worker_project_majority_and_tie():
    r = raw(links=[dispatch("ctx_1", started=1), dispatch("ctx_2", started=2), dispatch("ctx_3", started=3)])
    where = {"ctx_1": "acme/app", "ctx_2": "acme/app", "ctx_3": "acme/site"}
    assert orca.project_for(r, repos=REPOS, aliases={}, worker_repo=lambda d: where[d["ref"]])[0] == "DEMO"
    where = {"ctx_1": "acme/site", "ctx_2": "acme/app", "ctx_3": None}
    assert orca.project_for(r, repos=REPOS, aliases={}, worker_repo=lambda d: where[d["ref"]])[0] == "DEMO"


def test_git_remote_fallback(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "git@github.com:acme/site.git"], check=True)
    assert orca.git_origin(str(tmp_path)) == "acme/site"
    assert orca.git_origin(str(tmp_path / "missing")) is None
    rec = {"id": "r", "path": str(tmp_path), "gitRemoteIdentity": None, "upstream": None}
    assert orca.repo_name(rec, git_remote=orca.git_origin) == "acme/site"
    assert orca.repo_name({"gitRemoteIdentity": {"canonicalKey": "github.com/acme/app"}}, git_remote=None) == "acme/app"
    assert orca.repo_name({"upstream": {"owner": "acme", "repo": "x"}}, git_remote=None) == "acme/x"


# --- collect ---

def test_collect_replay():
    items = by_id(collect())
    assert set(items) == {"helper#1", "helper#2", "helper#2/ctx_aaa1", "helper#3", "helper#4", "helper#5",
                          "helper#5/ctx_bbb2", "helper#6", "helper#6/ctx_ccc3", "helper#6/ctx_ddd4",
                          "helper#6/ctx_eee5", "helper#7"}
    assert [i.external_id for i in collect()][:5] == ["helper#2/ctx_aaa1", "helper#5/ctx_bbb2",
                                                       "helper#6/ctx_ccc3", "helper#6/ctx_ddd4", "helper#6/ctx_eee5"]
    assert items["helper#1"].project_key is None and items["helper#1"].epic_key == "DEMO-E2"
    assert (items["helper#2"].project_key, items["helper#3"].project_key, items["helper#4"].project_key) == (
        "DEMO", "SITE", "DEMO")
    assert (items["helper#5"].project_key, items["helper#6"].project_key) == ("SITE", "SITE")
    assert items["helper#7"].project_key is None
    assert all(i.project_key == "SITE" for k, i in items.items() if k.startswith("helper#6/"))


def test_claims_list():
    items = by_id(collect())
    assert items["helper#2"].claims == ["github:acme/app#7", "orca:helper#2/ctx_aaa1"]
    assert items["helper#4"].claims == ["github:acme/app#3"]
    assert items["helper#3"].claims is None
    assert items["helper#4"].decision_codes == ["D-11", "D-12", "D-10"]


def test_no_project_item_sends_no_workers():
    r = raw(number=8, links=[dispatch("ctx_x")])
    run = fake_cli([r], workers={"ctx_x": "repo-9::/x"})
    items = by_id(collect(run_cli=run))
    assert set(items) == {"helper#8"} and items["helper#8"].claims is None


def test_closed_days_window():
    assert "helper#5" not in by_id(collect(closed_days=30))
    assert "helper#5/ctx_bbb2" not in by_id(collect(closed_days=30))
    assert "helper#6" in by_id(collect(closed_days=30))
    assert "helper#5" in by_id(collect(closed_days=0))


def test_pages_follow_next_cursor():
    calls = []
    replay = orca.replay_runner(FIX)

    def run(argv):
        calls.append(argv)
        return replay(argv)
    items = collect(run_cli=run)
    lists = [a for a in calls if a[1:4] == ["bot", "item", "list"]]
    assert lists[0][-2:] != ["--cursor", "2"] and lists[1][-2:] == ["--cursor", "2"]
    assert sum(1 for i in items if "/" not in i.external_id) == 7


def test_cache_is_used_and_written(tmp_path):
    calls = []
    replay = orca.replay_runner(FIX)

    def run(argv):
        calls.append(argv)
        return replay(argv)
    collect(tmp_path, run_cli=run)
    shows = [a for a in calls if "worker-show" in a]
    assert {a[4] for a in shows} == {"ctx_bbb9", "ctx_ccc3", "ctx_ddd4", "ctx_eee5"}
    assert json.loads((tmp_path / "cache.json").read_text())["ctx_bbb9"] == "repo-2"
    calls.clear()
    collect(tmp_path, run_cli=run)
    assert not [a for a in calls if "worker-show" in a]
    (tmp_path / "cache.json").write_text("not json")
    collect(tmp_path, run_cli=run)  # an unreadable cache is rebuilt


def test_item_count_equals_listed():
    listed = sum(len(json.loads((FIX / f).read_text())["result"]["items"]) for f in ("list-1.json", "list-2.json"))
    assert sum(1 for i in collect() if "/" not in i.external_id) == listed


# --- runner ---

def fake_cli(items, workers=None):
    workers = workers or {}

    def run(argv):
        orca.check_argv(argv[1:])
        if argv[1:3] == ["bot", "item"]:
            return json.dumps({"ok": True, "result": {"items": items, "nextCursor": None}})
        if argv[1:3] == ["repo", "list"]:
            return (FIX / "repos.json").read_text()
        ref = argv[4]
        return json.dumps({"ok": True, "result": {"workspace": workers.get(ref, "")}})
    return run


@pytest.mark.parametrize("argv", [
    ["bot", "item", "done", "1"], ["bot", "item", "list", "--bot", "h", "--all", "--json", "--limit", "100", "--x"],
    ["orchestration", "send", "--json"], ["orchestration", "worker-show", "--dispatch", "a;b", "--json"],
    ["repo", "add", "--json"], ["bot", "item", "list", "--bot", "h", "--all", "--json", "--limit", "100",
                                "--cursor", "-x"]])
def test_runner_refuses_other_commands(argv, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    with pytest.raises(SourceError, match="refused orca command"):
        orca.run_cli_subprocess(["orca", *argv])


def test_runner_accepts_the_three_commands():
    for argv in (["bot", "item", "list", "--bot", "Helper", "--all", "--json", "--limit", "100"],
                 ["bot", "item", "list", "--bot", "Helper", "--all", "--json", "--limit", "100", "--cursor", "abc="],
                 ["repo", "list", "--json"], ["orchestration", "worker-show", "--dispatch", "ctx_ab12", "--json"]):
        orca.check_argv(argv)


LIST = ["bot", "item", "list", "--bot", "Helper", "--all", "--json", "--limit", "100", "--cursor"]


@pytest.mark.parametrize("cursor", ["1797250000000:42", "ms:1797250000000:42", "abc=", "eyJhIjoxfQ=="])
def test_cursor_with_colons_is_accepted(cursor):
    orca.check_argv([*LIST, cursor])


@pytest.mark.parametrize("cursor", ["1797250000000 42", "1797250000000:42;rm", "ms:1;b", ":42", "-x", "a|b", "a$b",
                                    "a`b`", "a\nb", "a&b", "", "a" * 201])
def test_cursor_with_spaces_or_shell_characters_is_refused(cursor, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    with pytest.raises(SourceError, match="refused orca command"):
        orca.run_cli_subprocess(["orca", *LIST, cursor])


def test_colon_stays_refused_outside_the_cursor():
    with pytest.raises(SourceError, match="refused orca command"):
        orca.check_argv(["bot", "item", "list", "--bot", "a:b", "--all", "--json", "--limit", "100"])


def test_collect_pages_through_a_colon_cursor():
    pages = {None: {"items": [], "nextCursor": "1797250000000:42"}, "1797250000000:42": {"items": [], "nextCursor": None}}
    seen = []

    def run(argv):
        orca.check_argv(argv[1:])
        cursor = argv[argv.index("--cursor") + 1] if "--cursor" in argv else None
        seen.append(cursor)
        return json.dumps({"ok": True, "result": pages[cursor]})

    assert orca.collect(run, cli="orca", bot="Helper", prefix="helper", human="owner", repos={}, aliases={},
                        now=1_800_000_000) == []
    assert seen == [None, "1797250000000:42"]


def test_child_env_has_no_tokens(monkeypatch):
    seen = {}

    class P:
        returncode, stdout = 0, '{"ok": true, "result": {"repos": []}}'

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return P()
    monkeypatch.setenv("LB_TOKEN", "secret")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setenv("CUSTOM_TOKEN", "secret")
    monkeypatch.setenv("HOME", "/home/x")
    monkeypatch.setattr(subprocess, "run", fake_run)
    orca.run_cli_subprocess(["orca", "repo", "list", "--json"], exclude=("CUSTOM_TOKEN",))
    assert "HOME" in seen and not {"LB_TOKEN", "GITHUB_TOKEN", "CUSTOM_TOKEN"} & seen.keys()


def test_nonzero_exit_is_source_error(monkeypatch):
    class P:
        returncode, stdout = 3, ""
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: P())
    with pytest.raises(SourceError, match="orca exited 3"):
        orca.run_cli_subprocess(["orca", "repo", "list", "--json"])


def test_envelope_not_ok_is_source_error():
    run = lambda argv: json.dumps({"ok": False, "error": {"code": "bot_not_found", "message": "x"}})  # noqa: E731
    with pytest.raises(SourceError, match="orca error: bot_not_found"):
        collect(run_cli=run)
    with pytest.raises(SourceError, match="orca returned invalid JSON"):
        collect(run_cli=lambda argv: "not json")
