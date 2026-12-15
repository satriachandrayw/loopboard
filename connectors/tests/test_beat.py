"""The heartbeat (docs/design-task-page-f.md § The heartbeat marker, plan slice 4): with `send_beat = true` the Kanban
and Orca connectors send each agent run's newest beat (`beat_at`) and its short note (`beat_note`). Off, the payloads
are byte-for-byte what they were, so a Worker that predates the beat never sees the keys."""
import json
import sqlite3

from loopboard_connectors import kanban, orca
from loopboard_connectors.contract import Item
from test_kanban_events_db import TENANTS, fixture_events, last_line, list_only, make_db, payloads, run_cli_main
from test_orca import ALIASES, FIX as ORCA_FIX, NOW, REPOS, by_id, dispatch, raw

T0 = 1762901000


# --- Kanban ---

def beat_db(path, events=()):
    return make_db(path, list(fixture_events()) + list(events))


def kcollect(db, beat=True, progress=False, run=None):
    return kanban.collect(run or list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(db),
                          send_beat=beat, send_progress=progress)


def kby(items):
    return {i.external_id: i for i in items}


HEARTBEATS = [(3, "claimed", None, T0), (3, "heartbeat", {"note": "rendering run A"}, T0 + 60),
              (3, "heartbeat", None, T0 + 120), (7, "heartbeat", {"note": "old run note"}, T0 - 500)]


def test_kanban_beat_only_with_send_beat(tmp_path):
    db = beat_db(tmp_path / "k.db", HEARTBEATS)
    off = kcollect(db, beat=False)
    # Off: byte-for-byte what the code before the beat sent (no send_beat argument at all).
    assert payloads(off) == payloads(kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                                                    events_db=str(db)))
    assert all("beat_at" not in p and "beat_note" not in p for p in payloads(off))
    on = kby(kcollect(db))
    running = on["3"].to_payload()
    # The newest heartbeat is the beat; its note is the newest note of the current run.
    assert (running["beat_at"], running["beat_note"]) == (kanban._iso(T0 + 120), "rendering run A")
    # A card that ran before keeps its last beat (the Worker's `Not working · last beat`), without a note.
    done = on["7"].to_payload()
    assert done["beat_at"] == kanban._iso(T0 - 500) and "beat_note" not in done
    # A card that never beat sends neither key.
    assert "beat_at" not in on["1"].to_payload() and "beat_note" not in on["1"].to_payload()


def test_kanban_beat_note_cut_to_120(tmp_path):
    long = ("Report pipeline working (own copy, parser, two rule sets) as 46bc1c13; page module with all 34 "
            "sections written and the key tables tuned for sections one to six. Next: the rest.")
    db = beat_db(tmp_path / "k.db", [(3, "heartbeat", {"note": long}, T0)])
    note = kby(kcollect(db))["3"].to_payload()["beat_note"]
    assert len(note) <= 120 and note.endswith("…")
    assert "46bc1c13" not in note and note.startswith("Report pipeline working (own copy, parser, two rule sets);")
    # A note the plain-line rule empties (a bare link) is no note; the beat stays.
    db2 = beat_db(tmp_path / "k2.db", [(3, "heartbeat", {"note": "https://x.test/only"}, T0)])
    p = kby(kcollect(db2))["3"].to_payload()
    assert p["beat_at"] == kanban._iso(T0) and "beat_note" not in p


def test_kanban_note_of_an_earlier_run_is_not_shown(tmp_path):
    db = beat_db(tmp_path / "k.db", [(3, "heartbeat", {"note": "first run"}, T0), (3, "claimed", None, T0 + 10),
                                     (3, "heartbeat", None, T0 + 70)])
    p = kby(kcollect(db))["3"].to_payload()
    assert p["beat_at"] == kanban._iso(T0 + 70) and "beat_note" not in p


def test_kanban_beat_one_query_and_with_progress(tmp_path, monkeypatch):
    db = beat_db(tmp_path / "k.db", HEARTBEATS)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE task_comments (id INTEGER PRIMARY KEY, task_id TEXT NOT NULL, author TEXT NOT NULL, "
                 "body TEXT NOT NULL, created_at INTEGER NOT NULL)")
    conn.commit()
    conn.close()
    executed = []
    real_open = kanban.open_events_db

    class Spy:
        def __init__(self, c):
            self.c = c

        def execute(self, sql, *a):
            executed.append(sql)
            return self.c.execute(sql, *a)

        def close(self):
            self.c.close()

    monkeypatch.setattr(kanban, "open_events_db", lambda path: Spy(real_open(path)))
    run = list_only()
    both = kby(kcollect(db, progress=True, run=run))
    assert len(executed) == 1 and run.calls == [["hermes", "kanban", "list", "--archived", "--json"]]
    assert both["3"].to_payload()["beat_note"] == "rendering run A"
    executed.clear()
    alone = kby(kcollect(db))
    assert len(executed) == 1 and "task_comments" not in executed[0]
    assert alone["3"].to_payload()["beat_at"] == both["3"].to_payload()["beat_at"]


def test_kanban_beat_through_show_json():
    """Without events_db the connector reads `hermes kanban show --json`, whose events carry their payloads."""
    base = kanban.replay_runner(kanban.Path(__file__).parent / "fixtures" / "kanban")

    def run(argv):
        out = base(argv)
        if "show" in argv and argv[-2] == "3":
            d = json.loads(out)
            d["events"].append({"kind": "heartbeat", "payload": {"note": "gates running"}, "created_at": T0})
            return json.dumps(d)
        return out

    items = kby(kanban.collect(run, human="owner", tenants=TENANTS, board=None, send_beat=True))
    p = items["3"].to_payload()
    assert (p["beat_at"], p["beat_note"]) == (kanban._iso(T0), "gates running")


def test_payload_omits_beat_when_none():
    it = Item(source="kanban", external_id="1", title="T", url=None, status_category="todo", raw_status="todo",
              owner=None, waiting_on="source:kanban", blocked_reason=None, next_step=None, project_key=None,
              epic_key=None, last_activity_at="2026-01-01T00:00:00Z")
    assert "beat_at" not in it.to_payload() and "beat_note" not in it.to_payload()
    it.beat_at = "2026-01-01T00:00:00Z"
    assert it.to_payload()["beat_at"] == "2026-01-01T00:00:00Z" and "beat_note" not in it.to_payload()


def test_cli_kanban_send_beat_switch(tmp_path, capsys):
    db = beat_db(tmp_path / "k.db", HEARTBEATS)
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", "--events-db", str(db), cfg_extra='send_beat = "on"\n')
    assert code == 2 and last_line(out)["error"] == "[kanban] send_beat must be true or false"
    posted = []

    def post(url, body, headers):
        posted.append(json.loads(body))
        n = len(posted[-1]["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0}

    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(db), post=post, cfg_extra="send_beat = true\n")
    assert code == 0 and last_line(out)["beats"] == 2
    three = next(i for i in posted[0]["items"] if i["external_id"] == "3")
    assert three["beat_at"] == kanban._iso(T0 + 120)
    posted.clear()
    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(db), post=post)
    assert code == 0 and "beats" not in last_line(out)
    assert all("beat_at" not in i for i in posted[0]["items"])


# --- Orca ---

def show(liveness="live", last="38m ago", activity="idle", workspace="repo-1::/x", **over):
    """A concise `orchestration worker-show --json` result, as the Orca CLI prints it."""
    res = {"dispatchId": "ctx_w", "state": "ready", "stage": "input_accepted", "liveness": liveness,
           "activity": activity, "lastActivity": last, "workspace": workspace, **over}
    return {k: v for k, v in res.items() if v is not None}


def beat_cli(items, shows, calls):
    """A fake Orca CLI: `items` for the list, `shows[ref]` for worker-show; records every call."""
    def run(argv):
        orca.check_argv(argv[1:])
        calls.append(argv[1:])
        if argv[1:3] == ["bot", "item"]:
            return json.dumps({"ok": True, "result": {"items": items, "nextCursor": None}})
        if argv[1:3] == ["repo", "list"]:
            return (ORCA_FIX / "repos.json").read_text()
        return json.dumps({"ok": True, "result": shows[argv[4]]})
    return run


def ocollect(run, tmp_path=None, beat=True):
    return orca.collect(run, cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS, aliases=ALIASES,
                        cache=(tmp_path / "cache.json") if tmp_path else None, closed_days=0, now=NOW,
                        git_remote=lambda path: None, beat=beat)


def working_item(*dispatches, number=21, status="in_progress"):
    return raw(number=number, status=status, links=[{"kind": "pr", "ref": "acme/app#7"}, *dispatches])


def shows_of(n):
    return [c for c in n if c[:2] == ["orchestration", "worker-show"]]


def test_orca_beat_only_with_send_beat(tmp_path):
    item = working_item(dispatch("ctx_w", title="Build slice 4: the heartbeat marker"))
    calls = []
    run = beat_cli([item], {"ctx_w": show(last="38m ago")}, calls)
    off = ocollect(run, beat=False)
    assert all(not {"beat_at", "beat_note", "beat_idle"} & i.to_payload().keys() for i in off)
    # Off: byte-for-byte the payloads of the code before the beat (no beat argument at all; replay fixtures too).
    assert [json.dumps(i.to_payload()) for i in off] == [json.dumps(i.to_payload()) for i in orca.collect(
        beat_cli([item], {"ctx_w": show()}, []), cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS,
        aliases=ALIASES, cache=None, closed_days=0, now=NOW, git_remote=lambda path: None)]
    replay = dict(cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS, aliases=ALIASES, cache=None,
                  closed_days=0, now=NOW, git_remote=lambda path: None)
    assert [i.to_payload() for i in orca.collect(orca.replay_runner(ORCA_FIX), beat=False, **replay)] == [
        i.to_payload() for i in orca.collect(orca.replay_runner(ORCA_FIX), **replay)]
    on = by_id(ocollect(run))
    want = orca._iso((NOW - 38 * 60) * 1000)
    w, it = on["helper#21/ctx_w"].to_payload(), on["helper#21"].to_payload()
    assert (w["beat_at"], w["beat_note"]) == (want, "Build slice 4: the heartbeat marker")
    # The Orca item carries its working dispatch's beat too.
    assert (it["beat_at"], it["beat_note"]) == (want, "Build slice 4: the heartbeat marker")


def test_orca_beat_needs_live_liveness():
    for res in (show(liveness="exited"), show(liveness="unverifiable", last=None, activity=None),
                show(last=None), show(last="sometime"), show(liveness=None)):
        on = by_id(ocollect(beat_cli([working_item(dispatch("ctx_w"))], {"ctx_w": res}, [])))
        assert "beat_at" not in on["helper#21/ctx_w"].to_payload(), res
        assert "beat_at" not in on["helper#21"].to_payload(), res


def test_orca_beat_from_last_activity():
    cases = {"just now": NOW, "5m ago": NOW - 300, "2h ago": NOW - 7200, "3d ago": NOW - 3 * 86400}
    for last, at in cases.items():
        on = by_id(ocollect(beat_cli([working_item(dispatch("ctx_w"))], {"ctx_w": show(last=last)}, [])))
        assert on["helper#21/ctx_w"].to_payload()["beat_at"] == orca._iso(at * 1000), last
    # A worker waiting on its own background command is busy: it beats now, whatever its last output.
    busy = show(last="50m ago", activity="waiting on its background task `bash scripts/test.sh`")
    on = by_id(ocollect(beat_cli([working_item(dispatch("ctx_w"))], {"ctx_w": busy}, [])))
    assert on["helper#21/ctx_w"].to_payload()["beat_at"] == orca._iso(NOW * 1000)
    # `live (<detail>)` is still live.
    on = by_id(ocollect(beat_cli([working_item(dispatch("ctx_w"))], {"ctx_w": show(liveness="live (adopted)")}, [])))
    assert on["helper#21/ctx_w"].to_payload()["beat_at"] == orca._iso((NOW - 38 * 60) * 1000)


def test_orca_beat_reads_the_latest_dispatch_of_a_follow_up():
    d = dispatch("ctx_old", latest="ctx_new", title="Week plan: queue the posts")
    calls = []
    on = by_id(ocollect(beat_cli([working_item(d)], {"ctx_new": show(last="just now")}, calls)))
    assert on["helper#21/ctx_old"].to_payload()["beat_at"] == orca._iso(NOW * 1000)
    assert [c[3] for c in shows_of(calls)] == ["ctx_new"]


def test_orca_settled_dispatch_uses_cache(tmp_path):
    (tmp_path / "cache.json").write_text(json.dumps({"ctx_done": "repo-1", "ctx_w": "repo-1"}))
    done = dispatch("ctx_done", state="completed", settledAt=1799995000000)
    calls = []
    run = beat_cli([working_item(done, dispatch("ctx_w"))], {"ctx_w": show()}, calls)
    ocollect(run, tmp_path)
    # The working dispatch is read on every sync (its beat is live state); the settled one never.
    assert [c[3] for c in shows_of(calls)] == ["ctx_w"]
    calls.clear()
    ocollect(run, tmp_path)
    assert [c[3] for c in shows_of(calls)] == ["ctx_w"]
    calls.clear()
    ocollect(run, tmp_path, beat=False)
    assert shows_of(calls) == []


def test_orca_settled_dispatch_beats_at_its_settle_time():
    """A settled worker's last sign of life is when it settled (already in the item list, no read): its task can say
    `Not working · last beat <time>` instead of keeping the links-only marker. No note."""
    done = dispatch("ctx_done", state="completed", settledAt=1799995000000)
    gone = dispatch("ctx_gone", state="stopped", settledAt=None)
    parked = raw(number=22, status="waiting", links=[{"kind": "pr", "ref": "acme/app#8"}, done, gone])
    calls = []
    on = by_id(ocollect(beat_cli([parked], {}, calls)))
    w = on["helper#22/ctx_done"].to_payload()
    assert w["beat_at"] == orca._iso(1799995000000) and "beat_note" not in w
    assert "beat_at" not in on["helper#22/ctx_gone"].to_payload()
    it = on["helper#22"].to_payload()
    assert it["beat_at"] == orca._iso(1799995000000) and "beat_note" not in it
    assert shows_of(calls) == []
    # A working worker's beat wins over an older settled one, with its note.
    w2 = dispatch("ctx_w", title="Second pass")
    on = by_id(ocollect(beat_cli([working_item(done, w2)], {"ctx_w": show(last="just now")}, [])))
    assert (on["helper#21"].to_payload()["beat_at"], on["helper#21"].to_payload()["beat_note"]) == (
        orca._iso(NOW * 1000), "Second pass")


def test_orca_one_read_per_working_dispatch(tmp_path):
    """A working dispatch not yet in the cache is read once per run, for its repo and its beat alike."""
    calls = []
    ocollect(beat_cli([raw(number=21, status="in_progress", links=[dispatch("ctx_w")])], {"ctx_w": show()}, calls),
             tmp_path)
    assert [c[3] for c in shows_of(calls)] == ["ctx_w"]


def test_orca_item_takes_its_newest_worker_beat_and_cuts_the_note():
    a = dispatch("ctx_a", title="x" * 150)
    b = dispatch("ctx_b", title="Second worker")
    shows = {"ctx_a": show(last="just now"), "ctx_b": show(last="2h ago")}
    on = by_id(ocollect(beat_cli([working_item(a, b)], shows, [])))
    it = on["helper#21"].to_payload()
    assert it["beat_at"] == orca._iso(NOW * 1000)
    assert len(it["beat_note"]) <= 120 and it["beat_note"].endswith("…")
    assert on["helper#21/ctx_b"].to_payload()["beat_note"] == "Second worker"


def test_cli_orca_send_beat_switch(tmp_path, capsys):
    from test_cli import run_orca, summary
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", cfg_extra='send_beat = "yes"\n')
    assert code == 2 and summary(out)["error"] == "[orca] send_beat must be true or false"
    code, out, _ = run_orca(tmp_path, capsys, "--dry-run", "--closed-days", "0", cfg_extra="send_beat = true\n")
    assert code == 0 and "beats" in summary(out)


# --- #26: an idle Orca worker ---

def test_orca_idle_worker_says_so():
    """A live worker idle at its prompt (`activity: idle`) has ended its turn and waits for input: it beats at its
    last activity, which stays true, and says `beat_idle` so the Worker reads Not working instead of Quiet. Its Orca
    item says it too."""
    d = dispatch("ctx_w", title="Build #26")
    on = by_id(ocollect(beat_cli([working_item(d)], {"ctx_w": show(last="2h ago", activity="idle")}, [])))
    w, it = on["helper#21/ctx_w"].to_payload(), on["helper#21"].to_payload()
    assert (w["beat_at"], w["beat_note"], w["beat_idle"]) == (orca._iso((NOW - 7200) * 1000), "Build #26", True)
    assert (it["beat_at"], it["beat_idle"]) == (w["beat_at"], True)


def test_orca_mid_step_background_and_gone_are_not_idle():
    """Mid-step (`working`, also silent for hours, or stuck on its model), waiting on its own background command, or
    gone (not live, so no beat at all): none of them sends `beat_idle`, so a silent one still reads Quiet."""
    for res in (show(last="2h ago", activity="working"), show(last="just now", activity="working"),
                show(last="3h ago", activity="working, but no model output (likely stuck waiting on the model)"),
                show(last="50m ago", activity="waiting on its background task `bash scripts/test.sh`"),
                show(last="2h ago", activity=None),
                show(liveness="exited", activity="idle"), show(liveness="unverifiable", last=None, activity=None)):
        on = by_id(ocollect(beat_cli([working_item(dispatch("ctx_w"))], {"ctx_w": res}, [])))
        for p in (on["helper#21/ctx_w"].to_payload(), on["helper#21"].to_payload()):
            assert "beat_idle" not in p, res


def test_orca_idle_needs_a_readable_beat():
    """No beat, no idle flag: the Worker refuses `beat_idle` without `beat_at`."""
    on = by_id(ocollect(beat_cli([working_item(dispatch("ctx_w"))], {"ctx_w": show(last=None, activity="idle")}, [])))
    assert not {"beat_at", "beat_idle"} & on["helper#21/ctx_w"].to_payload().keys()


def test_orca_item_is_idle_only_when_every_working_worker_is():
    """An Orca item with two working workers is idle only when both are; a settled worker never makes it idle."""
    a, b = dispatch("ctx_a", title="First"), dispatch("ctx_b", title="Second")
    idle, busy = show(last="5m ago", activity="idle"), show(last="2h ago", activity="working")
    on = by_id(ocollect(beat_cli([working_item(a, b)], {"ctx_a": idle, "ctx_b": busy}, [])))
    assert on["helper#21/ctx_a"].to_payload()["beat_idle"] is True
    assert "beat_idle" not in on["helper#21/ctx_b"].to_payload()
    assert "beat_idle" not in on["helper#21"].to_payload()
    on = by_id(ocollect(beat_cli([working_item(a, b)], {"ctx_a": idle, "ctx_b": idle}, [])))
    assert on["helper#21"].to_payload()["beat_idle"] is True
    # a worker settled after the idle one went quiet: its settle time is the item's newest beat, the item stays idle
    done = dispatch("ctx_done", state="completed", settledAt=(NOW - 60) * 1000)
    on = by_id(ocollect(beat_cli([working_item(done, a)], {"ctx_a": show(last="2h ago", activity="idle")}, [])))
    it = on["helper#21"].to_payload()
    assert (it["beat_at"], it["beat_idle"]) == (orca._iso((NOW - 60) * 1000), True)
    assert "beat_idle" not in on["helper#21/ctx_done"].to_payload()


def test_payload_omits_beat_idle_unless_true():
    it = Item(source="orca", external_id="1", title="T", url=None, status_category="in_progress",
              raw_status="working", owner=None, waiting_on="agent:x", blocked_reason=None, next_step=None,
              project_key=None, epic_key=None, last_activity_at="2026-01-01T00:00:00Z",
              beat_at="2026-01-01T00:00:00Z")
    assert "beat_idle" not in it.to_payload()
    it.beat_idle = True
    assert it.to_payload()["beat_idle"] is True
