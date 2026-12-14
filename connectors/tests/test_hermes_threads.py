import json
from pathlib import Path

import pytest

from loopboard_connectors import cli, hermes_threads as ht
from loopboard_connectors.contract import SourceError

FIX = Path(__file__).parent / "fixtures" / "hermes-threads" / "replay.json"
NOW = 1_800_000_000


def sig(sid="cron:a", kind="cron_failed", **over):
    d = {"id": sid, "kind": kind, "title": "Cron A failed", "next_step": "Check the job",
         "link": "https://example.invalid/a", "seen_at": "2026-12-10T01:00:00Z"}
    d.update(over)
    return d


def run(tmp_path, signals, threshold=2, write_state=True):
    sp = tmp_path / "signals.json"
    sp.write_text(json.dumps({"signals": signals}))
    return ht.collect(sp, tmp_path / "state.json", human="owner", project_key="DEMO",
                      threshold=threshold, now=NOW, write_state=write_state)


def test_single_failed_run_makes_no_row(tmp_path):
    assert run(tmp_path, [sig()]) == []


def test_two_failed_runs_in_a_row_make_a_row(tmp_path):
    run(tmp_path, [sig()])
    rows = run(tmp_path, [sig()])
    assert [r.external_id for r in rows] == ["cron:a"]
    assert rows[0].source == "hermes-threads" and rows[0].project_key == "DEMO"


def test_absent_signal_resets_the_count(tmp_path):
    run(tmp_path, [sig()])
    run(tmp_path, [])
    assert run(tmp_path, [sig()]) == []
    assert [r.external_id for r in run(tmp_path, [sig()])] == ["cron:a"]


def test_row_closes_when_signal_absent_from_run(tmp_path):
    run(tmp_path, [sig()])
    assert len(run(tmp_path, [sig()])) == 1
    assert run(tmp_path, []) == []
    assert json.loads((tmp_path / "state.json").read_text()) == {}


def test_message_text_never_leaves_the_host(tmp_path):
    extra = {"message_text": "SYNTHETIC MESSAGE BODY", "body": "SYNTHETIC MESSAGE BODY",
             "session_key": "SYNTHETIC MESSAGE BODY"}
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps({"signals": [sig(**extra)]}))
    loaded = ht.load_signals(sp)
    assert set(loaded[0]) <= set(ht.FIELDS)
    run(tmp_path, [sig(**extra)])
    rows = run(tmp_path, [sig(**extra)])
    assert rows
    assert "SYNTHETIC MESSAGE BODY" not in json.dumps([r.to_payload() for r in rows])


def test_unknown_kinds_are_dropped(tmp_path):
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps({"signals": [sig("x:1", kind="surprise"), sig("x:2", kind="card_idle")]}))
    assert [s["id"] for s in ht.load_signals(sp)] == ["x:2"]


def test_replay_lists_dropped_items_from_9_10_13_14_dec(tmp_path):
    runs = json.loads(FIX.read_text())["runs"]
    assert [r["day"] for r in runs][0] == "2026-12-08" and len(runs) == 7
    sp, st = tmp_path / "signals.json", tmp_path / "state.json"
    got = {}
    for r in runs:
        sp.write_text(json.dumps({"signals": r["signals"]}))
        rows = ht.collect(sp, st, human="owner", project_key="DEMO", threshold=2, now=r["now"])
        got[r["day"]] = [x.external_id for x in rows]
        assert "SYNTHETIC MESSAGE BODY" not in json.dumps([x.to_payload() for x in rows])
    expected = {"2026-12-09": ["promise:syn-a"], "2026-12-10": ["promise:syn-a"],
                "2026-12-13": ["background:syn-e"],
                "2026-12-14": ["background:syn-c", "background:syn-e"]}
    assert {d: ids for d, ids in got.items() if ids} == expected


def test_scrubs_secret_shapes(tmp_path):
    secrets = ["ghp_" + "a" * 24, "lb_" + "b" * 20, "sk-" + "c" * 20]
    assert ht.scrub("x " + " ".join(secrets) + " y") == "x *** *** *** y"
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps({"signals": [sig(title="t " + secrets[0], next_step="n " + secrets[2])]}))
    s = ht.load_signals(sp)[0]
    assert s["title"] == "t ***" and s["next_step"] == "n ***"
    sp.write_text(json.dumps({"signals": [sig(title="x" * 500, next_step="y" * 500)]}))
    s = ht.load_signals(sp)[0]
    assert len(s["title"]) <= ht.MAX_TITLE and len(s["next_step"]) <= ht.MAX_NEXT_STEP


def test_missing_signals_file_is_source_error(tmp_path):
    with pytest.raises(SourceError):
        ht.load_signals(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    with pytest.raises(SourceError):
        ht.load_signals(bad)
    bad.write_text(json.dumps({"signals": {}}))
    with pytest.raises(SourceError):
        ht.load_signals(bad)


def test_dry_run_does_not_write_state(tmp_path):
    run(tmp_path, [sig()], write_state=False)
    assert not (tmp_path / "state.json").exists()
    cfg = tmp_path / "c.toml"
    cfg.write_text('[loopboard]\nurl = "https://loopboard.example.test"\n[hermes_threads]\n'
                   'signals_file = "signals.json"\nstate_file = "state.json"\nproject_key = "DEMO"\n')
    (tmp_path / "signals.json").write_text(json.dumps({"signals": [sig()]}))
    calls = []
    code = cli.main(["sync", "hermes-threads", "--config", str(cfg), "--dry-run"], env={},
                    post=lambda *a: calls.append(a), now=NOW)
    assert code == 0 and calls == [] and not (tmp_path / "state.json").exists()


def test_owner_is_agent_for_cron_failed_and_midturn():
    assert ht.owner_for("cron_failed", "owner") == "agent:hermes"
    assert ht.owner_for("midturn_stopped", "owner") == "agent:hermes"
    assert ht.owner_for("promise_forgotten", "owner") == "human:owner"
    agent = ht.row_for(sig(), human="owner", project_key="DEMO")
    assert agent.status_category == "in_progress" and agent.blocked_reason is None
    human = ht.row_for(sig(kind="card_idle"), human="owner", project_key="DEMO")
    assert human.status_category == "blocked" and human.blocked_reason == "needs_input"
    assert human.waiting_on == "human:owner" and human.last_activity_at == "2026-12-10T01:00:00Z"
