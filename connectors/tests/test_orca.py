import json
import subprocess
from pathlib import Path

import pytest

from loopboard_connectors import orca
from loopboard_connectors.contract import SourceError
from loopboard_connectors.runs import Skips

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


def collect(tmp_path=None, closed_days=0, run_cli=None, git_remote=None, **kw):
    cache = (tmp_path / "cache.json") if tmp_path else None
    return orca.collect(run_cli or orca.replay_runner(FIX), cli="orca", bot="Helper", prefix="helper",
                        human="owner", repos=REPOS, aliases=ALIASES, cache=cache, closed_days=closed_days,
                        now=NOW, git_remote=git_remote or (lambda path: None), **kw)


def by_id(items):
    return {i.external_id: i for i in items}


# --- mapping ---

@pytest.mark.parametrize("status,cat,waiting,reason", [
    ("planned", "todo", "agent:helper", None), ("in_progress", "in_progress", "agent:helper", None),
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
    assert it.next_step == "Worker running: Build it"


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
    assert (w("working").status_category, w("working").waiting_on) == ("in_progress", "agent:helper")
    assert (w("completed").status_category, w("completed").waiting_on) == ("done", None)
    assert w("failed").status_category == w("stopped").status_category == "canceled"
    odd = w("handed_off", agent="")
    assert (odd.status_category, odd.raw_status, odd.owner) == ("done", "handed_off", "agent:helper")
    assert (odd.external_id, odd.project_key, odd.title) == ("helper#9/ctx_a", "DEMO", "Build it")
    assert orca.map_worker(dispatch(title=None), item=raw(), prefix="helper", project="DEMO").title == "ctx_a"


@pytest.mark.parametrize("program", ["hermes", "claude", "codex", "", None])
def test_the_program_a_worker_runs_in_is_never_sent(program):
    """The bot that owns the item is named, whatever its workers run in (loopboard#103)."""
    done = dispatch("ctx_old", state="completed", agent=program, settledAt=1799992000000, report={"subject": "Built."})
    r = raw(status="in_progress", links=[url("acme/app/issues/3"), done, dispatch(agent=program)])
    items = by_id(collect(run_cli=fake_cli([r]), progress=False))
    item, worker, old = items["helper#9"], items["helper#9/ctx_a"], items["helper#9/ctx_old"]
    assert (item.owner, item.waiting_on, item.next_step) == ("agent:helper", "agent:helper", "Worker running: Build it")
    assert (worker.owner, worker.waiting_on) == ("agent:helper", "agent:helper")
    assert (old.owner, old.waiting_on) == ("agent:helper", None)
    assert orca.report_line(done, prefix="helper")["by"] == "helper"
    sent = json.dumps([i.to_payload() for i in items.values()])
    assert not program or program not in sent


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


# --- the issue an item links (loopboard#49) ---

def url(ref):
    return {"kind": "url", "ref": f"https://github.com/{ref}"}


def claims_of(*raws):
    items = by_id(collect(run_cli=fake_cli(list(raws))))
    return {k: i.claims for k, i in items.items()}


def test_an_item_claims_the_one_issue_it_links():
    r = raw(number=1, links=[{"kind": "pr", "ref": "acme/app#7"}, url("acme/app/issues/3")])
    assert claims_of(r) == {"helper#1": ["github-issues:acme/app#3", "github:acme/app#7"]}


def test_the_same_issue_linked_twice_is_one_issue():
    r = raw(number=1, links=[url("acme/app/issues/3"), url("acme/app/issues/3#issuecomment-5"),
                             url("acme/legacy/issues/3/"), url("acme/app/pull/9"), url("acme/app/issues"),
                             {"kind": "url", "ref": "https://tracker.example.com/acme/app/issues/4"},
                             {"kind": "file", "ref": "https://github.com/acme/app/issues/5"}])
    assert claims_of(r) == {"helper#1": ["github-issues:acme/app#3"]}


def test_an_item_that_links_several_issues_claims_none():
    r = raw(number=1, links=[url("acme/app/issues/3"), url("acme/site/issues/3")])
    assert claims_of(r) == {"helper#1": None}


def test_an_issue_that_several_items_link_is_claimed_by_none():
    one, umbrella = raw(number=1, links=[url("acme/app/issues/3")]), raw(
        number=2, links=[url("acme/app/issues/3"), url("acme/app/issues/4")])
    other = raw(number=3, links=[url("acme/app/issues/5")])
    assert claims_of(one, umbrella, other) == {
        "helper#1": None, "helper#2": None, "helper#3": ["github-issues:acme/app#5"]}


def test_an_item_closed_long_ago_still_counts_as_linking_its_issue():
    old = raw(number=1, status="done", closedAt=(NOW - 90 * 86400) * 1000, links=[url("acme/app/issues/3")])
    new = raw(number=2, links=[url("acme/app/issues/3")])
    items = by_id(collect(run_cli=fake_cli([old, new]), closed_days=30))
    assert set(items) == {"helper#2"} and items["helper#2"].claims is None


def test_an_issue_claim_is_never_cut_by_the_claims_limit():
    prs = [{"kind": "pr", "ref": f"acme/app#{n}"} for n in range(100, 160)]
    claims = claims_of(raw(number=1, links=[*prs, url("acme/app/issues/3")]))["helper#1"]
    assert len(claims) == orca.MAX_CLAIMS and claims[0] == "github-issues:acme/app#3"


# --- the task page an item links (loopboard#70) ---

BOARD = "https://lb.example.test/"


def page(path, base="https://lb.example.test"):
    return {"kind": "url", "ref": base + path}


def one(*links, board=BOARD, **over):
    items = collect(run_cli=fake_cli([raw(number=1, links=list(links), **over)]), board=board)
    return by_id(items)["helper#1"]


@pytest.mark.parametrize("path", ["/#/task/OTHER-7", "/#/task/OTHER-7/", "/tasks/OTHER-7", "/#/task/OTHER-7/fix-the-page"])
def test_an_item_names_the_one_task_whose_page_it_links(path):
    it = one(page(path), url("acme/app/issues/3"))
    assert (it.task_key, it.project_key, it.claims) == ("OTHER-7", "DEMO", ["github-issues:acme/app#3"])


def test_the_same_page_linked_twice_is_one_task():
    assert one(page("/#/task/OTHER-7"), page("/tasks/OTHER-7"), page("/#/task/OTHER-7/fix-the-page")).task_key == "OTHER-7"


@pytest.mark.parametrize("links", [
    [page("/#/task/OTHER-7"), page("/#/task/OTHER-8")],
    [page("/#/task/OTHER-7"), url("acme/app/issues/3"), url("acme/app/issues/4")]])
def test_an_item_that_links_several_pages_or_issues_names_no_task(links):
    assert one(url("acme/app"), *links).task_key is None


@pytest.mark.parametrize("link", [
    page("/#/epic/OTHER-E1"), page("/#/task/OTHER-E1"), page("/#/task/"), page("/#/task/OTHER-7x"), page("/"),
    page("/#/task/OTHER-7", base="https://lb.example.test.evil.test"),
    page("/#/task/OTHER-7", base="https://tracker.example"),
    {"kind": "file", "ref": "https://lb.example.test/#/task/OTHER-7"}, {"kind": "url", "ref": None}])
def test_any_other_link_names_no_task(link):
    assert one(url("acme/app"), link).task_key is None


# `orca bot item link <n> --ref url:<address>` is stored as a file link whose ref starts with `url:`.

def as_file(link):
    return {"kind": "file", "ref": f"url:{link['ref']}"}


def test_an_issue_link_stored_as_a_file_is_read_like_any_other():
    it = one(as_file(url("acme/app/issues/3")))
    assert (it.project_key, it.claims) == ("DEMO", ["github-issues:acme/app#3"])


def test_a_task_page_link_stored_as_a_file_is_read_like_any_other():
    it = one(as_file(page("/#/task/OTHER-7")), as_file(url("acme/app")))
    assert (it.task_key, it.project_key) == ("OTHER-7", "DEMO")


def test_the_same_address_in_both_forms_is_one_link():
    issue, task = url("acme/app/issues/3"), page("/#/task/OTHER-7")
    it = one(issue, as_file(issue), task, as_file(task))
    assert (it.task_key, it.claims) == ("OTHER-7", ["github-issues:acme/app#3"])


def test_two_issues_in_different_forms_are_still_two():
    it = one(url("acme/app/issues/3"), as_file(url("acme/app/issues/4")), page("/#/task/OTHER-7"))
    assert (it.task_key, it.claims) == (None, None)


def test_a_key_in_the_title_wins_over_the_linked_page():
    it = one(url("acme/app"), page("/#/task/OTHER-7"), title="[DEMO-3] Fix it")
    assert (it.task_key, it.title) == ("DEMO-3", "Fix it")


def test_an_item_with_only_a_task_page_takes_that_tasks_project():
    d = dispatch(state="completed", settledAt=1799992000000)
    items = by_id(collect(run_cli=fake_cli([raw(number=1, links=[page("/#/task/SITE-7"), d])]), board=BOARD))
    assert {k: i.project_key for k, i in items.items()} == {"helper#1": "SITE", "helper#1/ctx_a": "SITE"}
    # A project outside the repo map may not be on the board, and an unknown one refuses the whole request.
    it = one(page("/#/task/OTHER-7"))
    assert (it.task_key, it.project_key) == ("OTHER-7", None)


def test_without_the_boards_address_no_page_is_read():
    assert one(url("acme/app"), page("/#/task/OTHER-7"), board=None).task_key is None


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


# --- a worker Orca no longer has (`dispatch_not_found`) ---

def orca_process(monkeypatch, items, shows):
    """The Orca CLI as a process: `shows[ref]` is a worker's repo id, or the (exit code, stdout) it fails with."""
    class P:
        def __init__(self, returncode, stdout):
            self.returncode, self.stdout = returncode, stdout

    def fake_run(argv, **kw):
        if argv[1:3] == ["bot", "item"]:
            return P(0, json.dumps({"ok": True, "result": {"items": items, "nextCursor": None}}))
        if argv[1:3] == ["repo", "list"]:
            return P(0, (FIX / "repos.json").read_text())
        answer = shows[argv[4]]
        if isinstance(answer, tuple):
            return P(*answer)
        return P(0, json.dumps({"ok": True, "result": {"workspace": f"{answer}::/x", "liveness": "live",
                                                       "activity": "idle", "lastActivity": "just now"}}))
    monkeypatch.setattr(subprocess, "run", fake_run)
    return orca.run_cli_subprocess


def failed(code):
    return 1, json.dumps({"ok": False, "error": {"code": code, "message": "x"}})


GONE = failed("dispatch_not_found")


def missing(ref):
    """A dropped worker as `bot item list` shows it: only its id is left."""
    return dispatch(ref, state="missing", agent=None, title=None, started=None)


def test_a_gone_worker_does_not_stop_the_sync(monkeypatch, tmp_path):
    items = [raw(number=1, status="in_progress", links=[dispatch("ctx_gone"), dispatch("ctx_here")]),
             raw(number=2, links=[missing("ctx_old")])]
    run = orca_process(monkeypatch, items, {"ctx_gone": GONE, "ctx_here": "repo-1", "ctx_old": GONE})
    got = by_id(collect(tmp_path, run_cli=run, beat=True))
    assert got["helper#1"].project_key == "DEMO" and got["helper#1"].beat_at
    assert got["helper#1/ctx_here"].beat_at and got["helper#1/ctx_here"].beat_idle
    assert got["helper#1/ctx_gone"].beat_at is None and got["helper#1/ctx_gone"].beat_idle is None
    assert got["helper#2"].project_key is None


def test_a_gone_worker_is_not_cached_as_having_no_repo(monkeypatch, tmp_path):
    items = [raw(links=[dispatch("ctx_a", state="completed")])]
    assert collect(tmp_path, run_cli=orca_process(monkeypatch, items, {"ctx_a": GONE}))[-1].project_key is None
    got = collect(tmp_path, run_cli=orca_process(monkeypatch, items, {"ctx_a": "repo-1"}))
    assert got[-1].project_key == "DEMO"
    # Once its repo is known, the worker going away does not move the item.
    got = collect(tmp_path, run_cli=orca_process(monkeypatch, items, {"ctx_a": GONE}))
    assert got[-1].project_key == "DEMO"


def test_a_worker_orca_dropped_keeps_its_stored_record(monkeypatch):
    items = [raw(links=[{"kind": "pr", "ref": "acme/app#7"}, missing("ctx_old"), dispatch("ctx_b", state="completed")])]
    got = by_id(collect(run_cli=orca_process(monkeypatch, items, {}), beat=True))
    assert set(got) == {"helper#9", "helper#9/ctx_b"}  # an empty record would overwrite its title and state
    assert "orca:helper#9/ctx_old" in got["helper#9"].claims


@pytest.mark.parametrize("answer", [failed("runtime_unavailable"), (1, ""), (1, "not json"), (1, "[]"), (0, "not json")])
def test_a_worker_show_that_fails_while_orca_answers_costs_only_that_worker(monkeypatch, answer):
    skips = Skips()
    run = orca_process(monkeypatch, [raw(number=1, links=[dispatch("ctx_a")]),
                                     raw(number=2, links=[dispatch("ctx_b")])], {"ctx_a": answer, "ctx_b": "repo-1"})
    got = by_id(collect(run_cli=run, beat=True, skips=skips))
    assert {"helper#1", "helper#2", "helper#2/ctx_b"} <= set(got) and list(skips.reasons) == ["worker ctx_a"]


def test_a_worker_show_that_fails_because_orca_is_down_ends_the_sync():
    listed = json.dumps({"ok": True, "result": {"items": [raw(links=[dispatch("ctx_a")])], "nextCursor": None}})
    calls = []

    def run(argv):
        calls.append(argv[1:3])
        if argv[1:3] == ["bot", "item"]:
            return listed
        if argv[1:3] == ["repo", "list"] and calls.count(["repo", "list"]) == 1 and len(calls) < 3:
            return (FIX / "repos.json").read_text()
        raise SourceError("orca exited 1")
    with pytest.raises(SourceError, match="orca exited 1"):
        collect(run_cli=run, beat=True)


def test_envelope_not_ok_is_source_error():
    run = lambda argv: json.dumps({"ok": False, "error": {"code": "bot_not_found", "message": "x"}})  # noqa: E731
    with pytest.raises(SourceError, match="orca error: bot_not_found"):
        collect(run_cli=run)
    with pytest.raises(SourceError, match="orca returned invalid JSON"):
        collect(run_cli=lambda argv: "not json")


# --- runner progress (send_progress; docs/design-task-page-f.md, Part A) ---

def event(n, kind="commented", actor="bot", text="", at=1799990000000, chat=None, **data):
    who = {"kind": actor, **({"chatId": chat} if chat else {})}
    return {"id": f"e{n}", "kind": kind, "actor": who, "data": {"text": text, **data}, "at": at + n}


def progress_cli(items, shows, calls=None):
    """A fake Orca CLI: `items` for the list, `shows[number]` = all of an item's events, oldest first, paged 2 at
    a time the way `bot item show` pages (nextCursor = the last id of a full page; `--after` reads on from it)."""
    base = fake_cli(items, workers={"ctx_w": "repo-1::/x"})

    def run(argv):
        if calls is not None:
            calls.append(argv[1:])
        if argv[1:4] != ["bot", "item", "show"]:
            return base(argv)
        orca.check_argv(argv[1:])
        evs = shows[int(argv[4])]
        if "--after" in argv:
            after = argv[argv.index("--after") + 1]
            evs = evs[[e["id"] for e in evs].index(after) + 1:]
        page = evs[:2]
        res = {"item": {}, "events": page}
        if len(evs) > 2:
            res["nextCursor"] = page[-1]["id"]
        return json.dumps({"ok": True, "result": res})
    return run


def open_item(number=21, **over):
    return raw(**{"number": number, "status": "in_progress", "links": [{"kind": "pr", "ref": "acme/app#7"}],
                  "owner": {"name": "Helper"}, **over})


def pcollect(run, tmp_path=None, progress=True):
    return orca.collect(run, cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS, aliases=ALIASES,
                        cache=(tmp_path / "cache.json") if tmp_path else None, closed_days=0, now=NOW,
                        git_remote=lambda path: None, progress=progress)


def test_orca_progress_only_with_send_progress():
    calls = []
    shows = {21: [event(1, text="Queued.")]}
    off = pcollect(progress_cli([open_item()], shows, calls), progress=False)
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]
    assert all("progress" not in i.to_payload() for i in off)
    # Off: byte-for-byte the payloads of the code before progress (the replay fixtures too).
    assert [json.dumps(i.to_payload()) for i in collect()] == [
        json.dumps(i.to_payload()) for i in orca.collect(orca.replay_runner(FIX), cli="orca", bot="Helper",
                                                         prefix="helper", human="owner", repos=REPOS,
                                                         aliases=ALIASES, cache=None, closed_days=0, now=NOW,
                                                         git_remote=lambda path: None, progress=False)]
    assert all("progress" not in i.to_payload() for i in collect())
    on = by_id(pcollect(progress_cli([open_item()], shows)))
    assert on["helper#21"].to_payload()["progress"] == [
        {"ref": "e1", "at": orca._iso(1799990000001), "by": "Helper", "kind": "comment", "text": "Queued."}]


def test_orca_bot_comments_use_plain_line():
    shows = {21: [event(n, text=f"Step {n} done as b4866d8 at 10:35 UTC. Details follow.") for n in range(1, 8)]
             + [event(8, text="**Carousels** are queued (https://x.test/p/1).\n\nMore later."),
                event(9, text="https://x.test/only-a-link")]}
    item = by_id(pcollect(progress_cli([open_item()], shows)))["helper#21"]
    lines = item.to_payload()["progress"]
    # Newest first, at most 5, every text through plain_line; a line left empty is skipped.
    assert [ln["ref"] for ln in lines] == ["e8", "e7", "e6", "e5", "e4"]
    assert lines[0]["text"] == "Carousels are queued."
    assert lines[1]["text"] == "Step 7 done."
    assert all(ln["kind"] == "comment" and ln["by"] == "Helper" for ln in lines)


def test_orca_owner_comments_never_sent():
    shows = {21: [event(1, text="Bot line."), event(2, actor="owner", text="Owner answer."),
                  event(3, kind="status", text="x", **{"from": "a", "to": "b"}),
                  event(4, actor="owner", kind="status"), event(5, kind="linked")]}
    item = by_id(pcollect(progress_cli([open_item()], shows)))["helper#21"]
    assert [ln["text"] for ln in item.to_payload()["progress"]] == ["Bot line."]


def test_orca_by_falls_back_to_the_configured_bot():
    shows = {21: [event(1, text="Queued.")]}
    r = open_item()
    del r["owner"]
    item = by_id(pcollect(progress_cli([r], shows)))["helper#21"]
    assert item.to_payload()["progress"][0]["by"] == "Helper"


def test_orca_report_subject_only():
    d = dispatch("ctx_w", state="completed", settledAt=1799995000000, agent="Claude Code",
                 report={"subject": "PR #7 ready to merge: head 119512cf, checks green. More here.",
                         "body": "SECRET BODY never read"})
    r = open_item(links=[{"kind": "pr", "ref": "acme/app#7"}, d])
    items = by_id(pcollect(progress_cli([r], {21: []})))
    w = items["helper#21/ctx_w"].to_payload()
    assert w["progress"] == [{"ref": "report:ctx_w", "at": orca._iso(1799995000000), "by": "helper",
                              "kind": "report", "text": "PR #7 ready to merge: head, checks green."}]
    assert "SECRET" not in json.dumps([i.to_payload() for i in items.values()])
    # A worker with no report (still working) sends no line.
    r2 = open_item(links=[{"kind": "pr", "ref": "acme/app#7"}, dispatch("ctx_w")])
    assert "progress" not in by_id(pcollect(progress_cli([r2], {21: []})))["helper#21/ctx_w"].to_payload()


def test_orca_reads_item_again_only_when_it_moved(tmp_path):
    calls = []
    evs = [event(n, text=f"Line {n}.") for n in range(1, 6)]
    shows = {21: evs, 22: [event(9, text="Closed item line.")]}
    items = [open_item(), raw(number=22, status="done", links=[{"kind": "pr", "ref": "acme/app#8"}])]
    run = progress_cli(items, shows, calls)
    first = by_id(pcollect(run, tmp_path))
    shown = [c for c in calls if c[:3] == ["bot", "item", "show"]]
    # Paged through every event once (2 per page: no cursor, then --after the last id of each full page).
    assert shown == [["bot", "item", "show", "21", "--json"], ["bot", "item", "show", "21", "--after", "e2", "--json"],
                     ["bot", "item", "show", "21", "--after", "e4", "--json"], ["bot", "item", "show", "22", "--json"]]
    # A closed item never seen open is read too (issue #88).
    assert [ln["ref"] for ln in first["helper#22"].to_payload()["progress"]] == ["e9"]
    state = json.loads((tmp_path / "cache.json").read_text())["progress"]
    assert state["21"]["last_event"] == "e5" and state["21"]["last_activity"] == 1799990000000

    # Nothing moved: no read, the stored lines are sent again (ingest stores each once).
    calls.clear()
    again = by_id(pcollect(run, tmp_path))
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]
    assert again["helper#21"].to_payload()["progress"] == first["helper#21"].to_payload()["progress"]

    # It moved (and closed): read only what came after the last seen event.
    evs.append(event(6, text="Done: all posted."))
    items[0] = open_item(status="done", lastActivityAt=1799999000000)
    calls.clear()
    moved = by_id(pcollect(progress_cli(items, shows, calls), tmp_path))
    assert [c for c in calls if c[:3] == ["bot", "item", "show"]] == [
        ["bot", "item", "show", "21", "--after", "e5", "--json"]]
    assert [ln["ref"] for ln in moved["helper#21"].to_payload()["progress"]] == ["e6", "e5", "e4", "e3", "e2"]


def test_orca_progress_state_keeps_the_worker_cache(tmp_path):
    (tmp_path / "cache.json").write_text(json.dumps({"ctx_old": "repo-1"}))
    pcollect(progress_cli([open_item()], {21: [event(1, text="Queued.")]}), tmp_path)
    state = json.loads((tmp_path / "cache.json").read_text())
    assert state["ctx_old"] == "repo-1" and "21" in state["progress"]
    # The worker cache reader ignores the progress map.
    assert orca._load_cache(tmp_path / "cache.json") == {"ctx_old": "repo-1"}


def test_orca_show_argv_allowlisted(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    for argv in (["bot", "item", "show", "21"], ["bot", "item", "show", "x1", "--json"],
                 ["bot", "item", "show", "21", "--after", "e1;rm", "--json"],
                 ["bot", "item", "show", "21", "--after", "1", "--json"],
                 ["bot", "item", "show", "21", "--json", "--after", "e1"],
                 ["bot", "item", "comment", "21", "--json"]):
        with pytest.raises(SourceError, match="refused orca command"):
            orca.run_cli_subprocess(["orca", *argv])
    for argv in (["bot", "item", "show", "21", "--json"], ["bot", "item", "show", "21", "--after", "e4012", "--json"]):
        orca.check_argv(argv)


def test_orca_show_replay_fixture():
    items = by_id(orca.collect(orca.replay_runner(FIX), cli="orca", bot="Helper", prefix="helper", human="owner",
                               repos=REPOS, aliases=ALIASES, cache=None, closed_days=0, now=NOW,
                               git_remote=lambda path: None, progress=True))
    lines = items["helper#2"].to_payload()["progress"]
    assert [ln["text"] for ln in lines] == ["The landing page draft is ready for your review.",
                                            "Started the landing page draft."]


# --- decision codes from the item's history of asks (GitHub issue #33) ---

C1, C2 = "chat-1", "chat-2"


def asked(*pairs):
    return [{"code": c, "chat": chat} for c, chat in pairs]


def test_orca_item_sends_the_codes_its_bot_asked_with_their_chat(tmp_path):
    """An answered ask leaves the open question; the item still sends its code, with the chat that posted it, on
    every later sync, as `asked_codes` (the Worker links it only to an ask born in that chat)."""
    shows = {21: [event(1, text="Which layout? (D-11)\n   - a) cards\n   - b) table", chat=C1),
                  event(2, actor="owner", text="a) cards (D-99 is mine, never read)"),
                  event(3, text="Done. Next: push it? (D-12)", chat=C2),
                  event(4, text="Push now? (D-13)", chat=C1)]}
    run = progress_cli([open_item(question={"text": "Push now? (D-13)"})], shows)
    first = by_id(pcollect(run, tmp_path))["helper#21"]
    assert first.decision_codes == ["D-13"]
    assert first.asked_codes == asked(("D-12", C2), ("D-11", C1))
    # Nothing moved: no read, the kept codes are sent again; the open question has gone.
    calls = []
    again = by_id(pcollect(progress_cli([open_item()], shows, calls), tmp_path))["helper#21"]
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]
    assert again.decision_codes is None
    assert again.asked_codes == asked(("D-13", C1), ("D-12", C2), ("D-11", C1))
    assert json.loads((tmp_path / "cache.json").read_text())["progress"]["21"]["asked"] == [
        ["D-13", C1], ["D-12", C2], ["D-11", C1]]
    assert again.to_payload()["asked_codes"] == asked(("D-13", C1), ("D-12", C2), ("D-11", C1))


def test_orca_asked_codes_newest_first_at_most_twenty():
    shows = {21: [event(n, text=f"Pick one (D-{n})", chat=C1) for n in range(1, 31)]}
    item = by_id(pcollect(progress_cli([open_item(description="Started by D-50.")], shows)))["helper#21"]
    assert item.decision_codes == ["D-50"]
    assert item.asked_codes == asked(*((f"D-{n}", C1) for n in range(30, 10, -1)))


def test_orca_a_code_posted_from_two_chats_keeps_the_newest():
    shows = {21: [event(1, text="Pick? (D-7)", chat=C1), event(2, text="Reminder: D-7", chat=C2)]}
    item = by_id(pcollect(progress_cli([open_item()], shows)))["helper#21"]
    assert item.asked_codes == asked(("D-7", C2))


def test_orca_state_from_before_asked_codes_is_read_again_once(tmp_path):
    """A cache written before asked codes were kept reads the item's whole history once, keeping its lines."""
    shows = {21: [event(1, text="Pick? (D-7)", chat=C1), event(2, text="Queued.", chat=C1)]}
    (tmp_path / "cache.json").write_text(json.dumps({"progress": {"21": {
        "last_activity": 1799990000000, "last_event": "e2",
        "lines": [{"ref": "e2", "at": orca._iso(1799990000002), "by": "Helper", "kind": "comment", "text": "Queued."}]}}}))
    calls = []
    item = by_id(pcollect(progress_cli([open_item()], shows, calls), tmp_path))["helper#21"]
    assert [c for c in calls if c[:3] == ["bot", "item", "show"]][0] == ["bot", "item", "show", "21", "--json"]
    assert item.asked_codes == asked(("D-7", C1))
    assert [ln["ref"] for ln in item.to_payload()["progress"]] == ["e2", "e1"]
    calls.clear()
    pcollect(progress_cli([open_item()], shows, calls), tmp_path)
    assert not [c for c in calls if c[:3] == ["bot", "item", "show"]]


def test_orca_asked_codes_need_send_progress():
    shows = {21: [event(1, text="Pick? (D-7)", chat=C1)]}
    item = by_id(pcollect(progress_cli([open_item()], shows), progress=False))["helper#21"]
    assert item.asked_codes is None and "asked_codes" not in item.to_payload()


def test_orca_open_question_wins_over_another_items_history():
    """A code an item's open question or description names now is sent by that item only, never from another
    item's history, so the item the owner is answering on gets the decision."""
    shows = {21: [event(1, text="Pick? (D-7)", chat=C1), event(2, text="Also (D-8)", chat=C1)],
             22: [event(3, text="Next? (D-9)", chat=C1)]}
    items = [open_item(), open_item(number=22, links=[{"kind": "pr", "ref": "acme/app#8"}],
                                    question={"text": "Still open: D-7"})]
    got = by_id(pcollect(progress_cli(items, shows)))
    assert got["helper#21"].asked_codes == asked(("D-8", C1))
    assert (got["helper#22"].decision_codes, got["helper#22"].asked_codes) == (["D-7"], asked(("D-9", C1)))
