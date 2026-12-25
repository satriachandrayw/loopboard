import copy
import json
from pathlib import Path

import pytest

from loopboard_connectors import kanban
from loopboard_connectors.contract import SourceError

FIX = Path(__file__).parent / "fixtures" / "kanban"
TENANTS = {"demo": "DEMO"}


def load(name):
    return json.loads((FIX / name).read_text())


def item_for(i):
    show = load(f"show-{i}.json")
    return kanban.map_task(show["task"], show, human="owner", tenants=TENANTS)


def mk(status, assignee="builder", **kw):
    task = {"id": 99, "title": "T", "status": status, "assignee": assignee, "tenant": "demo",
            "created_at": 1762900000, "started_at": None, "completed_at": None}
    task.update(kw)
    return task, {"task": task, "events": []}


@pytest.mark.parametrize("i,cat,waiting,reason,owner", [
    (1, "todo", "human:owner", None, None),
    (2, "todo", "agent:builder", None, "agent:builder"),
    (3, "in_progress", "agent:builder", None, "agent:builder"),
    (4, "review", "human:owner", None, "agent:builder"),
    (5, "blocked", "human:owner", "needs_input", "agent:builder"),
    (6, "blocked", "source:kanban", "other", "agent:builder"),
    (7, "done", None, None, "agent:builder"),
    (8, "canceled", None, None, "agent:builder"),
])
def test_status_mapping(i, cat, waiting, reason, owner):
    it = item_for(i)
    assert (it.status_category, it.waiting_on) == (cat, waiting)
    assert it.blocked_reason == reason
    assert it.owner == owner
    assert it.next_step is None and it.url is None and it.source == "kanban"


def test_ready_and_unassigned_todo():
    t, s = mk("ready")
    it = kanban.map_task(t, s, human="owner", tenants=TENANTS)
    assert (it.status_category, it.waiting_on) == ("todo", "agent:builder")
    t, s = mk("todo", assignee=None)
    it = kanban.map_task(t, s, human="owner", tenants=TENANTS)
    assert (it.status_category, it.waiting_on, it.owner) == ("todo", "source:kanban", None)


def test_scheduled_is_todo_waiting_on_kanban():
    # A scheduled card is parked until a time or event; the Kanban waker un-parks it.
    t, s = mk("scheduled")
    it = kanban.map_task(t, s, human="owner", tenants=TENANTS)
    assert (it.status_category, it.waiting_on, it.owner) == ("todo", "source:kanban", "agent:builder")
    assert it.raw_status == "scheduled" and it.blocked_reason is None


def test_unknown_status_is_source_error():
    t, s = mk("weird")
    with pytest.raises(SourceError):
        kanban.map_task(t, s, human="owner", tenants=TENANTS)


def test_tenant_maps_to_project_key():
    assert item_for(2).project_key == "DEMO"
    t, s = mk("todo", tenant="other")
    assert kanban.map_task(t, s, human="owner", tenants=TENANTS).project_key is None


def test_last_activity_uses_latest_event():
    t, s = mk("todo")
    s["events"] = [{"kind": "x", "payload": {}, "created_at": 1762999999}]
    it = kanban.map_task(t, s, human="owner", tenants=TENANTS)
    assert it.last_activity_at == "2025-11-13T02:13:19Z"


def test_epoch_timestamps_emitted_as_utc_iso():
    t, s = mk("todo", created_at=0)
    assert kanban.map_task(t, s, human="owner", tenants=TENANTS).last_activity_at == "1970-01-01T00:00:00Z"


def test_free_text_never_in_payload():
    for i in range(1, 9):
        assert "SECRET-BODY" not in json.dumps(item_for(i).to_payload())


def test_block_kind_from_newest_blocked_event():
    assert item_for(5).blocked_reason == "needs_input"  # older event is transient
    t, s = mk("blocked")
    s["events"] = [
        {"kind": "blocked", "payload": {"kind": "needs_input"}, "created_at": 10},
        {"kind": "blocked", "payload": {"kind": "transient"}, "created_at": 20},
    ]
    assert kanban.map_task(t, s, human="owner", tenants=TENANTS).blocked_reason == "other"


def test_collect_replay_matches_expected_board():
    exp = load("expected-board.json")
    items = kanban.collect(kanban.replay_runner(FIX), human="owner", tenants=TENANTS, board=None)
    cats = {}
    for it in items:
        cats[it.status_category] = cats.get(it.status_category, 0) + 1
    assert cats == exp["categories"]
    assert sum(1 for it in items if it.status_category != "canceled") == exp["unfiled"]


def test_one_show_failure_costs_only_that_card():
    base = kanban.replay_runner(FIX)

    def run(argv):
        if argv[-2:] == ["5", "--json"] or ("show" in argv and "5" in argv):
            raise SourceError("boom")
        return base(argv)

    whole = {i.external_id for i in kanban.collect(base, human="owner", tenants=TENANTS, board=None)}
    got = {i.external_id for i in kanban.collect(run, human="owner", tenants=TENANTS, board=None)}
    assert got == whole - {"5"}


def test_every_show_failing_fails_the_run():
    base = kanban.replay_runner(FIX)

    def run(argv):
        if "show" in argv:
            raise SourceError("boom")
        return base(argv)

    with pytest.raises(SourceError, match="boom"):
        kanban.collect(run, human="owner", tenants=TENANTS, board=None)


def test_missing_field_costs_only_that_card():
    lst = load("list.json")
    del lst[0]["status"]
    base = kanban.replay_runner(FIX)

    def run(argv):
        return json.dumps(lst) if "list" in argv else base(argv)

    got = {i.external_id for i in kanban.collect(run, human="owner", tenants=TENANTS, board=None)}
    assert got == {str(t["id"]) for t in lst[1:]}


def test_board_flag_and_argv():
    seen = []
    base = kanban.replay_runner(FIX)

    def run(argv):
        seen.append(argv)
        return base(argv)

    kanban.collect(run, human="owner", tenants=TENANTS, board="b1")
    assert seen[0] == ["hermes", "kanban", "--board", "b1", "list", "--archived", "--json"]
    assert seen[1][:5] == ["hermes", "kanban", "--board", "b1", "show"]


def test_collect_includes_archived_cards():
    task, show = mk("archived")
    seen = []

    def run(argv):
        seen.append(argv)
        return json.dumps([task] if "list" in argv else show)

    items = kanban.collect(run, human="owner", tenants=TENANTS, board=None)
    assert "--archived" in seen[0]
    assert [i.status_category for i in items] == ["canceled"]


def test_replay_missing_file(tmp_path):
    with pytest.raises(SourceError):
        kanban.replay_runner(tmp_path)(["hermes", "kanban", "list", "--json"])


import pytest as _pt


@_pt.mark.parametrize("mutate", [
    lambda s: s.update(events=None),
    lambda s: s.update(events=["x"]),
    lambda s: s.update(events=[{"kind": "blocked", "payload": {}}]),
    lambda s: s.update(events=[{"kind": "blocked", "payload": {}, "created_at": "abc"}]),
])
def test_malformed_events_fail_run(mutate):
    base = kanban.replay_runner(FIX)

    def run(argv):
        out = base(argv)
        if "show" in argv:
            s = json.loads(out)
            s["task"]["status"] = "blocked"
            mutate(s)
            return json.dumps(s)
        return out

    with pytest.raises(SourceError):
        kanban.collect(run, human="owner", tenants=TENANTS, board=None)


def test_replay_with_board_arg():
    run = kanban.replay_runner(FIX)
    assert json.loads(run(["hermes", "kanban", "--board", "b", "list", "--json"]))
    assert json.loads(run(["hermes", "kanban", "--board", "b", "show", "2", "--json"]))["task"]["id"] == 2
    with pytest.raises(SourceError):
        run(["hermes", "kanban", "--board", "show", "--json"])


def test_long_title_truncated_to_300():
    t, s = mk("todo", title="x" * 301)
    assert len(kanban.map_task(t, s, human="owner", tenants=TENANTS).title) == 300


@pytest.mark.parametrize("bad", ["two words", "a" * 65, "bad/char", "x\n"])
def test_invalid_assignee_falls_back(bad):
    for status in ("todo", "running", "review", "done"):
        t, s = mk(status, assignee=bad)
        it = kanban.map_task(t, s, human="owner", tenants=TENANTS)
        assert it.owner is None
        assert it.waiting_on in (None, "human:owner", "source:kanban")
    t, s = mk("running", assignee=bad)
    assert kanban.map_task(t, s, human="owner", tenants=TENANTS).waiting_on == "source:kanban"


def test_subprocess_env_is_minimal(monkeypatch):
    import subprocess

    seen = {}

    def fake_run(argv, **kw):
        seen["env"] = kw.get("env")
        return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

    for k, v in {"PATH": "/usr/bin", "HOME": "/h", "LANG": "C", "HERMES_HOME": "/x",
                 "GITHUB_TOKEN": "gh_secret", "LB_TOKEN": "lb_secret", "OTHER": "o"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(subprocess, "run", fake_run)
    kanban.run_cli_subprocess(["hermes", "kanban", "list", "--json"])
    env = seen["env"]
    assert env is not None
    assert env["PATH"] == "/usr/bin" and env["HERMES_HOME"] == "/x"
    assert "GITHUB_TOKEN" not in env and "LB_TOKEN" not in env and "OTHER" not in env


def test_subprocess_env_excludes_configured_token_vars(monkeypatch):
    import subprocess

    seen = {}

    def fake_run(argv, **kw):
        seen["env"] = kw.get("env")
        return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

    monkeypatch.setenv("HERMES_LB_TOKEN", "lb_secret")
    monkeypatch.setenv("HERMES_GH_TOKEN", "gh_secret")
    monkeypatch.setenv("HERMES_HOME", "/x")
    monkeypatch.setattr(subprocess, "run", fake_run)
    kanban.run_cli_subprocess(["hermes", "kanban", "list", "--json"],
                              exclude=("HERMES_LB_TOKEN", "HERMES_GH_TOKEN"))
    env = seen["env"]
    assert "HERMES_LB_TOKEN" not in env and "HERMES_GH_TOKEN" not in env
    assert env["HERMES_HOME"] == "/x"


def test_cli_passes_configured_token_names_to_child(monkeypatch, tmp_path):
    import json
    from loopboard_connectors import cli

    cfg = tmp_path / "c.toml"
    cfg.write_text('[loopboard]\nurl = "http://localhost:1"\ntoken_env = "HERMES_LB_TOKEN"\n'
                   '[github]\ntoken_env = "HERMES_GH_TOKEN"\n[kanban.tenants]\n')
    seen = {}

    def fake(argv, *, exclude=()):
        seen["exclude"] = set(exclude)
        return "[]"

    monkeypatch.setattr(kanban, "run_cli_subprocess", fake)
    cli.main(["sync", "kanban", "--config", str(cfg), "--dry-run"], env={"HERMES_LB_TOKEN": "t"})
    assert seen["exclude"] == {"HERMES_LB_TOKEN", "HERMES_GH_TOKEN"}


def test_cli_excludes_default_github_token_when_section_absent(monkeypatch, tmp_path):
    from loopboard_connectors import cli

    cfg = tmp_path / "c.toml"
    cfg.write_text('[loopboard]\nurl = "http://localhost:1"\ntoken_env = "LB_TOKEN"\n[kanban.tenants]\n')
    seen = {}

    def fake(argv, *, exclude=()):
        seen["exclude"] = set(exclude)
        return "[]"

    monkeypatch.setattr(kanban, "run_cli_subprocess", fake)
    cli.main(["sync", "kanban", "--config", str(cfg), "--dry-run"], env={"GITHUB_TOKEN": "g"})
    assert seen["exclude"] == {"LB_TOKEN", "GITHUB_TOKEN"}


def test_hermes_named_github_token_absent_from_child_env(monkeypatch, tmp_path):
    import subprocess
    from loopboard_connectors import cli

    cfg = tmp_path / "c.toml"
    cfg.write_text('[loopboard]\nurl = "http://localhost:1"\ntoken_env = "LB_TOKEN"\n'
                   '[github]\ntoken_env = "HERMES_GH_TOKEN"\n[kanban.tenants]\n')
    seen = {}

    def fake_run(argv, **kw):
        seen["env"] = kw.get("env")
        return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

    monkeypatch.setenv("HERMES_GH_TOKEN", "gh_secret")
    monkeypatch.setenv("HERMES_HOME", "/x")
    monkeypatch.setattr(subprocess, "run", fake_run)
    cli.main(["sync", "kanban", "--config", str(cfg), "--dry-run"], env={})
    assert "HERMES_GH_TOKEN" not in seen["env"]
    assert seen["env"]["HERMES_HOME"] == "/x"


@pytest.mark.parametrize("drop", [True, False])
def test_missing_or_null_title_is_source_error(drop):
    task, show = mk("todo")
    if drop:
        del task["title"]
    else:
        task["title"] = None
    with pytest.raises(SourceError, match="title"):
        kanban.map_task(task, show, human="owner", tenants=TENANTS)
    with pytest.raises(SourceError, match="title"):
        kanban.collect(lambda argv: json.dumps([task] if "list" in argv else show),
                       human="owner", tenants=TENANTS, board=None)


# v1a.4: [EPIC-KEY] title prefix


def test_title_prefix_sets_epic_key_and_strips_title():
    task, show = mk("todo", title="[DEMO-E5] Add checkout retry")
    i = kanban.map_task(task, show, human="owner", tenants=TENANTS)
    assert (i.epic_key, i.title) == ("DEMO-E5", "Add checkout retry")
    task, show = mk("todo", title="  [AB2-E12]   Spaced out")
    i = kanban.map_task(task, show, human="owner", tenants=TENANTS)
    assert (i.epic_key, i.title) == ("AB2-E12", "Spaced out")


def test_untagged_title_has_no_epic_key():
    task, show = mk("todo", title="Plain task")
    i = kanban.map_task(task, show, human="owner", tenants=TENANTS)
    assert (i.epic_key, i.title) == (None, "Plain task")


def test_task_prefix_sets_task_key_and_strips_title():
    task, show = mk("todo", title="[DEMO-12] Add checkout retry")
    i = kanban.map_task(task, show, human="owner", tenants=TENANTS)
    assert (i.task_key, i.epic_key, i.title) == ("DEMO-12", None, "Add checkout retry")
    assert i.to_payload()["task_key"] == "DEMO-12"


def test_payload_omits_progress_when_none():
    task, show = mk("running")
    assert "progress" not in kanban.map_task(task, show, human="owner", tenants=TENANTS).to_payload()
    assert "progress" not in kanban.map_task(task, show, human="owner", tenants=TENANTS,
                                             send_progress=True).to_payload()
