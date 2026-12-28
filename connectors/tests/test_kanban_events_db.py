"""[kanban] events_db: every listed card's events from the Hermes SQLite file in one
read-only query, instead of one `hermes kanban show` per card."""
import json
import sqlite3
import time
from pathlib import Path

import pytest

from loopboard_connectors import cli, kanban
from loopboard_connectors.contract import SourceError

FIX = Path(__file__).parent / "fixtures" / "kanban"
TENANTS = {"demo": "DEMO"}
TOKEN = "lb_supersecrettoken"

SCHEMA = ("CREATE TABLE task_events (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, "
          "run_id INTEGER, kind TEXT NOT NULL, payload TEXT, created_at INTEGER NOT NULL)")


def load(name):
    return json.loads((FIX / name).read_text())


def make_db(path, events, schema=SCHEMA):
    """events: iterable of (task_id, kind, payload dict or None, created_at)."""
    conn = sqlite3.connect(path)
    conn.execute(schema)
    events = list(events)
    if events:
        conn.executemany(
            "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, ?, ?, ?)",
            [(t, k, None if p is None else json.dumps(p), c) for t, k, p, c in events])
    conn.commit()
    conn.close()
    return path


def fixture_events():
    for task in load("list.json"):
        for e in load(f"show-{task['id']}.json")["events"]:
            yield task["id"], e["kind"], e["payload"], e["created_at"]


@pytest.fixture
def fixture_db(tmp_path):
    return make_db(tmp_path / "kanban.db", fixture_events())


def list_only(lst=None):
    """A run_cli that serves `list` (from the fixtures unless given) and records every call."""
    calls = []
    base = kanban.replay_runner(FIX)

    def run(argv):
        calls.append(argv)
        if "show" in argv:
            raise AssertionError("show must not run when events_db is set")
        return base(argv) if lst is None else json.dumps(lst)

    run.calls = calls
    return run


def payloads(items):
    return [it.to_payload() for it in items]


# Same board both ways


def test_events_db_gives_expected_board(fixture_db):
    exp = load("expected-board.json")
    items = kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                           events_db=str(fixture_db))
    cats = {}
    for it in items:
        cats[it.status_category] = cats.get(it.status_category, 0) + 1
    assert cats == exp["categories"]
    assert sum(1 for it in items if it.status_category != "canceled") == exp["unfiled"]


def test_events_db_matches_replay_item_for_item(fixture_db):
    replay = kanban.collect(kanban.replay_runner(FIX), human="owner", tenants=TENANTS, board=None)
    db = kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                        events_db=str(fixture_db))
    assert payloads(db) == payloads(replay)
    assert next(it for it in db if it.external_id == "5").blocked_reason == "needs_input"
    assert next(it for it in db if it.external_id == "6").blocked_reason == "other"


def test_task_without_events_gets_empty_list(tmp_path):
    db = make_db(tmp_path / "k.db", [])
    items = kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                           events_db=str(db))
    assert len(items) == len(load("list.json"))


# No subprocess per card


def test_events_db_runs_list_only(fixture_db):
    run = list_only()
    kanban.collect(run, human="owner", tenants=TENANTS, board=None, events_db=str(fixture_db))
    assert run.calls == [["hermes", "kanban", "list", "--archived", "--json"]]


def test_events_db_keeps_board_on_list(fixture_db):
    run = list_only()
    kanban.collect(run, human="owner", tenants=TENANTS, board="b1", events_db=str(fixture_db))
    assert run.calls == [["hermes", "kanban", "--board", "b1", "list", "--archived", "--json"]]


# Read-only


def test_events_db_connection_is_read_only(fixture_db):
    conn = kanban.open_events_db(str(fixture_db))
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO task_events (task_id, kind, payload, created_at) "
                         "VALUES (1, 'x', NULL, 1)")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE other (x)")
    finally:
        conn.close()
    check = sqlite3.connect(fixture_db)
    assert check.execute("SELECT COUNT(*) FROM task_events WHERE kind = 'x'").fetchone() == (0,)
    check.close()


def test_collect_leaves_db_unchanged(fixture_db):
    before = Path(fixture_db).read_bytes()
    kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(fixture_db))
    assert Path(fixture_db).read_bytes() == before


# Fail closed


def test_missing_file_is_source_error(tmp_path):
    with pytest.raises(SourceError, match="events_db"):
        kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                       events_db=str(tmp_path / "absent.db"))
    assert not (tmp_path / "absent.db").exists()


def test_db_without_task_events_is_source_error(tmp_path):
    p = tmp_path / "k.db"
    conn = sqlite3.connect(p)
    conn.execute("CREATE TABLE tasks (id INTEGER)")
    conn.commit()
    conn.close()
    with pytest.raises(SourceError, match="events_db"):
        kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(p))


@pytest.mark.parametrize("missing", ["task_id", "kind", "payload", "created_at"])
def test_db_missing_column_is_source_error(tmp_path, missing):
    cols = [c for c in ("task_id INTEGER", "kind TEXT", "payload TEXT", "created_at INTEGER")
            if not c.startswith(missing + " ")]
    p = tmp_path / "k.db"
    conn = sqlite3.connect(p)
    conn.execute(f"CREATE TABLE task_events (id INTEGER PRIMARY KEY, {', '.join(cols)})")
    conn.commit()
    conn.close()
    with pytest.raises(SourceError, match="events_db"):
        kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(p))


def test_not_a_database_is_source_error(tmp_path):
    p = tmp_path / "k.db"
    p.write_bytes(b"this is not sqlite" * 100)
    with pytest.raises(SourceError, match="events_db"):
        kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(p))


def test_locked_db_is_source_error(tmp_path, monkeypatch):
    db = make_db(tmp_path / "k.db", fixture_events())
    real_connect = sqlite3.connect
    monkeypatch.setattr(kanban.sqlite3, "connect",
                        lambda *a, **kw: real_connect(*a, **{**kw, "timeout": 0.05}))
    writer = real_connect(db, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(SourceError, match="events_db"):
            kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                           events_db=str(db))
    finally:
        writer.execute("ROLLBACK")
        writer.close()


@pytest.mark.parametrize("payload", ["not json", "[1, 2]", '"str"'])
def test_malformed_blocked_payload_costs_only_that_card(tmp_path, payload):
    db = make_db(tmp_path / "k.db", [])
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO task_events (task_id, kind, payload, created_at) "
                 "VALUES (5, 'blocked', ?, 1762900600)", (payload,))
    conn.commit()
    conn.close()
    got = {i.external_id for i in kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                                                 events_db=str(db))}
    assert len(got) > 1 and "5" not in got


def cli_cfg(tmp_path, extra=""):
    p = tmp_path / "config.toml"
    p.write_text('[loopboard]\nurl = "https://lb.example.test/"\ntoken_env = "LB_TOKEN"\n'
                 f'[general]\nhuman = "owner"\n[kanban]\n{extra}[kanban.tenants]\ndemo = "DEMO"\n')
    return p


def run_cli_main(tmp_path, capsys, *extra, cfg_extra="", run_cli=None, post=None):
    argv = ["sync", "kanban", "--config", str(cli_cfg(tmp_path, cfg_extra)), *extra]
    code = cli.main(argv, env={"LB_TOKEN": TOKEN}, post=post,
                    run_cli=list_only() if run_cli is None else run_cli)
    out = capsys.readouterr()
    return code, out.out


def last_line(out):
    return json.loads(out.strip().splitlines()[-1])


@pytest.mark.parametrize("kind", ["missing", "no_table", "no_column"])
def test_cli_fail_closed_exits_1(tmp_path, capsys, kind):
    p = tmp_path / "k.db"
    if kind == "no_table":
        make_db(p, [], schema="CREATE TABLE tasks (id INTEGER)")
    elif kind == "no_column":
        make_db(p, [], schema="CREATE TABLE task_events (id INTEGER PRIMARY KEY, task_id INTEGER, "
                              "kind TEXT, payload TEXT)")
    posted = []
    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(p),
                             post=lambda *a: posted.append(a))
    assert code == 1
    line = last_line(out)
    assert set(line) == {"connector", "error"}
    assert line["connector"] == "kanban" and "events_db" in line["error"]
    assert posted == []


# CLI wiring


def test_cli_flag_reads_events_db(tmp_path, capsys, fixture_db):
    run = list_only()
    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(fixture_db), "--dry-run",
                             run_cli=run)
    assert code == 0
    assert last_line(out)["collected"] == 8
    assert run.calls == [["hermes", "kanban", "list", "--archived", "--json"]]


def test_cli_config_key_reads_events_db(tmp_path, capsys, fixture_db):
    run = list_only()
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", run_cli=run,
                             cfg_extra=f'events_db = "{fixture_db.as_posix()}"\n')
    assert code == 0
    assert last_line(out)["collected"] == 8
    assert len(run.calls) == 1


def test_cli_flag_wins_over_config(tmp_path, capsys, fixture_db):
    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(fixture_db), "--dry-run",
                             cfg_extra=f'events_db = "{(tmp_path / "absent.db").as_posix()}"\n')
    assert code == 0
    assert last_line(out)["collected"] == 8


def test_cli_without_events_db_still_runs_show(tmp_path, capsys):
    seen = []
    base = kanban.replay_runner(FIX)

    def run(argv):
        seen.append(argv)
        return base(argv)

    code, _ = run_cli_main(tmp_path, capsys, "--dry-run", run_cli=run)
    assert code == 0
    assert len(seen) == 1 + len(load("list.json"))


def test_cli_replay_ignores_config_events_db(tmp_path, capsys):
    argv = ["sync", "kanban", "--config",
            str(cli_cfg(tmp_path, f'events_db = "{(tmp_path / "absent.db").as_posix()}"\n')),
            "--cli-replay", str(FIX), "--dry-run"]
    assert cli.main(argv, env={}) == 0
    assert last_line(capsys.readouterr().out)["collected"] == 8


def test_cli_replay_with_events_db_flag_is_config_error(tmp_path, capsys, fixture_db):
    argv = ["sync", "kanban", "--config", str(cli_cfg(tmp_path)), "--cli-replay", str(FIX),
            "--events-db", str(fixture_db), "--dry-run"]
    assert cli.main(argv, env={}) == 2
    assert last_line(capsys.readouterr().out)["connector"] == "kanban"


def test_cli_non_string_events_db_is_config_error(tmp_path, capsys):
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", cfg_extra="events_db = 7\n")
    assert code == 2
    assert "events_db" in last_line(out)["error"]


# Free text never leaves


def test_free_text_in_events_never_leaves(tmp_path, capsys, monkeypatch):
    events = list(fixture_events()) + [
        (5, "blocked", {"kind": "needs_input", "reason": "SECRET-REASON"}, 1762999000),
        (6, "commented", {"body": "SECRET-COMMENT", "author": "owner"}, 1762999001),
        (6, "blocked", {"kind": "transient", "reason": "SECRET-REASON"}, 1762999002),
    ]
    db = make_db(tmp_path / "k.db", events)
    seen_shows = []
    real_map = kanban.map_task

    def spy(task, show, **kw):
        seen_shows.append(show)
        return real_map(task, show, **kw)

    monkeypatch.setattr(kanban, "map_task", spy)
    items = kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                           events_db=str(db))
    emitted = json.dumps(payloads(items))
    handed = json.dumps(seen_shows)
    for secret in ("SECRET-REASON", "SECRET-COMMENT"):
        assert secret not in emitted
        assert secret not in handed
    assert next(it for it in items if it.external_id == "5").blocked_reason == "needs_input"

    post_bodies = []

    def post(url, body, headers):
        post_bodies.append(body if isinstance(body, str) else body.decode())
        n = len(json.loads(body)["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0}

    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(db), post=post)
    assert code == 0
    for secret in ("SECRET-REASON", "SECRET-COMMENT"):
        assert secret not in out
        assert all(secret not in b for b in post_bodies)


# Scale


def test_300_tasks_with_50_events_each_under_5s(tmp_path):
    n_tasks, n_events = 300, 50
    statuses = list(kanban.CATEGORY)
    tasks = [{"id": i, "title": f"Task {i}", "status": statuses[i % len(statuses)],
              "assignee": "builder", "tenant": "demo", "created_at": 1762900000 + i,
              "started_at": None, "completed_at": None} for i in range(1, n_tasks + 1)]
    events = []
    for t in tasks:
        for j in range(n_events):
            kind = "blocked" if j == n_events - 1 else "progress"
            payload = {"kind": "needs_input", "reason": "SECRET-REASON"} if kind == "blocked" \
                else {"note": "SECRET-COMMENT"}
            events.append((t["id"], kind, payload, 1762900000 + t["id"] * 100 + j))
    db = make_db(tmp_path / "k.db", events)
    run = list_only(tasks)
    start = time.perf_counter()
    items = kanban.collect(run, human="owner", tenants=TENANTS, board=None, events_db=str(db))
    elapsed = time.perf_counter() - start
    assert len(items) == n_tasks
    assert len(run.calls) == 1
    assert elapsed < 5
    assert "SECRET" not in json.dumps(payloads(items))


# Runner progress with send_progress (docs/design-task-page-f.md, Part A)

COMMENTS = ("CREATE TABLE task_comments (id INTEGER PRIMARY KEY, task_id TEXT NOT NULL, author TEXT NOT NULL, "
            "body TEXT NOT NULL, created_at INTEGER NOT NULL)")


def progress_db(path, events=(), comments=()):
    """events: (task_id, kind, payload, created_at); comments: (task_id, author, body, created_at)."""
    make_db(path, list(fixture_events()) + list(events))
    conn = sqlite3.connect(path)
    conn.execute(COMMENTS)
    conn.executemany("INSERT INTO task_comments (task_id, author, body, created_at) VALUES (?, ?, ?, ?)",
                     list(comments))
    conn.commit()
    conn.close()
    return path


def by_ext(items):
    return {it.external_id: it for it in items}


def pcollect(db, progress=True, run=None):
    return kanban.collect(run or list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(db),
                          send_progress=progress)


def test_kanban_progress_only_with_send_progress(tmp_path, fixture_db):
    db = progress_db(tmp_path / "p.db", events=[(4, "completed", {"summary": "Shipped the reader."}, 1762999000)],
                     comments=[(4, "builder", "Tests pass.", 1762998000)])
    off = pcollect(db, progress=False)
    # Off: byte-for-byte what the code before progress sent (no send_progress argument at all).
    assert payloads(off) == payloads(kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None,
                                                    events_db=str(db)))
    assert all("progress" not in p for p in payloads(off))
    # A DB without the comments table still works with the switch off.
    assert payloads(pcollect(fixture_db, progress=False)) == payloads(
        kanban.collect(list_only(), human="owner", tenants=TENANTS, board=None, events_db=str(fixture_db)))
    on = by_ext(pcollect(db))
    assert [ln["text"] for ln in on["4"].to_payload()["progress"]] == ["Shipped the reader.", "Tests pass."]


def test_kanban_comments_and_summaries_newest_five(tmp_path):
    t0 = 1763000000
    events = [(3, "review_requested", {"summary": "Review round one is ready.", "implementer": "x"}, t0 + 10),
              (3, "completed", {"summary": "Done and merged.", "result_len": 0}, t0 + 70),
              (3, "blocked", {"kind": "transient", "reason": "Waiting for the API key."}, t0 + 55),
              (3, "blocked", {"kind": "needs_input", "reason": "initial_status"}, t0 + 45),
              (3, "heartbeat", {"note": "still rendering"}, t0 + 80),
              (3, "commented", {"body": "event copy of a comment"}, t0 + 81),
              (3, "completed", {"result_len": 0}, t0 + 82)]
    comments = [(3, "builder", f"Step {n} done.", t0 + n * 10) for n in range(1, 7)] + [
        (3, "default", "Asked the owner about the copy.", t0 + 65)]
    items = by_ext(pcollect(progress_db(tmp_path / "p.db", events, comments)))
    lines = items["3"].to_payload()["progress"]
    assert [(ln["kind"], ln["text"], ln["by"]) for ln in lines] == [
        ("result", "Done and merged.", "builder"),
        ("comment", "Asked the owner about the copy.", "hermes"),
        ("comment", "Step 6 done.", "builder"),
        ("blocked", "Waiting for the API key.", "builder"),
        ("comment", "Step 5 done.", "builder"),
    ]
    assert lines[0]["ref"].startswith("event:") and lines[1]["ref"].startswith("comment:")
    assert lines[0]["at"] == kanban._iso(t0 + 70)
    # A card without lines sends no progress key.
    assert "progress" not in items["1"].to_payload()


def test_kanban_lines_use_plain_line(tmp_path):
    t0 = 1763000000
    comments = [(3, "reviewer", "## Review\n**Approved** as b4866d8 at 10:35 UTC (https://x.test/r/1). Two nits.\n\nDetails.",
                 t0)]
    events = [(3, "completed", {"summary": "https://x.test/only"}, t0 + 5)]
    lines = by_ext(pcollect(progress_db(tmp_path / "p.db", events, comments)))["3"].to_payload()["progress"]
    assert [ln["text"] for ln in lines] == ["Review Approved."]


def test_kanban_events_db_one_pass_still(tmp_path, monkeypatch):
    db = progress_db(tmp_path / "p.db", comments=[(3, "builder", "Tests pass.", 1763000000)])
    executed = []
    real_open = kanban.open_events_db

    class Spy:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *a):
            executed.append(sql)
            return self.conn.execute(sql, *a)

        def close(self):
            self.conn.close()

    monkeypatch.setattr(kanban, "open_events_db", lambda path: Spy(real_open(path)))
    run = list_only()
    pcollect(db, run=run)
    assert len(executed) == 1 and "task_comments" in executed[0]
    assert run.calls == [["hermes", "kanban", "list", "--archived", "--json"]]
    executed.clear()
    pcollect(db, progress=False)
    assert len(executed) == 1 and "task_comments" not in executed[0]


def test_kanban_progress_db_left_unchanged(tmp_path):
    db = progress_db(tmp_path / "p.db", comments=[(3, "builder", "Tests pass.", 1763000000)])
    before = Path(db).read_bytes()
    pcollect(db)
    assert Path(db).read_bytes() == before


def test_cli_send_progress_needs_events_db(tmp_path, capsys, fixture_db):
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", cfg_extra="send_progress = true\n")
    assert code == 2 and last_line(out)["error"] == "[kanban] send_progress needs events_db"
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", cfg_extra='send_progress = "on"\n')
    assert code == 2 and last_line(out)["error"] == "[kanban] send_progress must be true or false"
    db = progress_db(tmp_path / "p.db", comments=[(3, "builder", "Tests pass.", 1763000000)])
    posted = []

    def post(url, body, headers):
        posted.append(json.loads(body))
        n = len(posted[-1]["items"])
        return {"accepted": n, "created": n, "updated": 0, "skipped_older": 0}

    code, out = run_cli_main(tmp_path, capsys, "--events-db", str(db), post=post, cfg_extra="send_progress = true\n")
    # The comment, plus the fixtures' three block reasons (read only with the switch on).
    assert code == 0 and last_line(out)["progress_lines"] == 4
    assert posted[0] == {"source": "kanban", "items": []}  # no place yet: it asks the board how far it got
    three = next(i for i in posted[1]["items"] if i["external_id"] == "3")
    assert three["progress"][0]["text"] == "Tests pass."
