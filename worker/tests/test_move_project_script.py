"""worker/scripts/move_project.py on a local SQLite copy: dry run, rehearsal, apply with an undo file, undo."""
import importlib.util
import json
import sqlite3
from pathlib import Path

from tests.test_moves import NOW, SPEC, seed

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "move_project.py"
spec = importlib.util.spec_from_file_location("move_project", SCRIPT)
mp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mp)

PLAN = {**SPEC, "reorganise": {
    "new_epics": [{"title": "Order pages", "goal": "Orders in one place.", "waiting_on": "agent:coder",
                   "tasks": ["LAW-1", "LAW-6"]}],
    "renames": {"CHECK-E1": "Existing work"}}}


async def copy(tmp_path) -> Path:
    db = tmp_path / "copy.db"
    conn = sqlite3.connect(db)
    conn.execute("pragma synchronous = off")
    for f in sorted((SCRIPT.parents[1] / "migrations").glob("*.sql")):
        conn.executescript(f.read_text())
    conn.commit()
    conn.close()
    await seed(mp.SqliteRepo(db))
    return db


def plan_file(tmp_path, plan=PLAN) -> str:
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan))
    return str(p)


def keys(db, project):
    conn = sqlite3.connect(db)
    rows = conn.execute("select t.key from tasks t join projects p on p.id = t.project_id where p.key = ? "
                        "order by t.seq", (project,)).fetchall()
    conn.close()
    return [r[0] for r in rows]


async def test_dry_run_lists_and_writes_nothing(tmp_path, capsys):
    db = await copy(tmp_path)
    before = keys(db, "LAW")
    assert await mp.run(mp.argparse.Namespace(plan=plan_file(tmp_path), sqlite=str(db), snapshot=None, apply=False,
                                              rehearse=False, undo=None, out=None)) == 0
    out = capsys.readouterr().out
    assert "LAW-E2 -> CHECK-E2" in out and "LAW-3 -> CHECK-3" in out and "LAW-5 -> CHECK-4" in out
    assert "Moving with none of the words in them (check these belong) (1):\n  LAW-6" in out
    assert keys(db, "LAW") == before


async def test_problems_exit_1_and_write_nothing(tmp_path, capsys):
    db = await copy(tmp_path)
    code = await mp.run(mp.argparse.Namespace(plan=plan_file(tmp_path, {**PLAN, "tasks": ["LAW-99"]}), sqlite=str(db),
                                              snapshot=None, apply=True, rehearse=False, undo=None, out=str(tmp_path)))
    assert code == 1 and "task LAW-99 not found" in capsys.readouterr().out
    assert "CHECK-2" not in keys(db, "CHECK")


async def test_rehearse_applies_then_undoes_on_the_copy(tmp_path, capsys):
    db = await copy(tmp_path)
    before = keys(db, "LAW")
    await mp.run(mp.argparse.Namespace(plan=plan_file(tmp_path), sqlite=str(db), snapshot=None, apply=False,
                                       rehearse=True, undo=None, out=None))
    out = capsys.readouterr().out
    assert "CHECK-2  epic CHECK-E3" in out and "rehearsal undo: 4 of 4 tasks back in LAW" in out
    assert keys(db, "LAW") == before


async def test_apply_writes_an_undo_file_that_undoes_everything(tmp_path, capsys):
    db = await copy(tmp_path)
    before = keys(db, "LAW")
    await mp.run(mp.argparse.Namespace(plan=plan_file(tmp_path), sqlite=str(db), snapshot=None, apply=True,
                                       rehearse=False, undo=None, out=str(tmp_path)))
    undo = next(tmp_path.glob("move-undo-*.json"))
    saved = json.loads(undo.read_text())
    assert saved["reorganise"]["epics_created"] == ["CHECK-E3"]
    assert keys(db, "CHECK") == ["CHECK-1", "CHECK-2", "CHECK-3", "CHECK-4", "CHECK-5"]
    await mp.run(mp.argparse.Namespace(plan=plan_file(tmp_path), sqlite=str(db), snapshot=None, apply=False,
                                       rehearse=False, undo=str(undo), out=None))
    assert keys(db, "LAW") == before and keys(db, "CHECK") == ["CHECK-1"]
    conn = sqlite3.connect(db)
    epics = dict(conn.execute("select key, title || '|' || manual_column from epics").fetchall())
    assert epics["CHECK-E1"].startswith("Existing|") and epics["CHECK-E3"].endswith("|canceled")


async def test_snapshot_builds_a_fresh_copy(tmp_path):
    snap = tmp_path / "snap.json"
    snap.write_text(json.dumps({"projects": [{"id": 7, "key": "LAW", "name": "Law", "created_at": NOW}]}))
    db = tmp_path / "c.db"
    mp.load_snapshot(snap, db)
    conn = sqlite3.connect(db)
    assert conn.execute("select key from projects").fetchall() == [("LAW",)]
    assert conn.execute("select count(*) from key_redirects").fetchone() == (0,)
