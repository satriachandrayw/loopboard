"""worker/scripts/link_open_decisions.py on a local SQLite copy (LOOPBOARD-181): today's link rule, run once over the
open decisions without a card. Dry run writes nothing; apply links (event, project, mirror task) with an undo file,
skips a decision that changed since the plan; undo puts the decision back; the rest are listed by where asked."""
import importlib.util
import json
import sqlite3
from pathlib import Path

from tests.test_decision_links_any_project import CLOSED, answered, two_projects
from tests.test_ingest import post, setup
from tests.test_ingest_decisions import ask_item
from tests.test_reads import mk_item

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "link_open_decisions.py"
spec = importlib.util.spec_from_file_location("link_open_decisions", SCRIPT)
lo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lo)


async def board(make_app, client_for, tmp_path) -> Path:
    """Decisions made before the Paperclip issue they name was on the board (so the rule found no card then), the
    issue added afterwards, saved to a SQLite file."""
    app, repo, t = await setup(make_app, client_for)
    _, _, pid = await two_projects(repo)
    await post(client_for, app, t, [
        ask_item("D-1", question="CLIP-9: release the hold?", project_key="DEMO",
                 dec={"asked_in": {"kind": "job", "name": "PasPoto triage", "ref": "j1"}}),
        ask_item("D-2", question="Disk is 89% full: delete more?", project_key="DEMO",
                 dec={"asked_in": {"kind": "job", "name": "worktree-gc", "ref": "j2"}}),
        ask_item("D-3", question="CLIP-9 again?", **CLOSED, dec=answered()),  # closed: left alone
        ask_item("D-4", question="CLIP-9 by hand?", project_key="DEMO", dec={}),  # filed by hand below
        ask_item("D-5", question="Rebuild on another server?", project_key="DEMO",
                 dec={"asked_in": {"kind": "orca_chat", "name": "Home", "ref": "c-home"}}),
    ])
    await repo.execute("update decisions set link_how = 'manual' where reply_code = 'D-4'")
    epic = (await repo.first("select id from epics where key = 'OTHER-E1'"))["id"]
    await mk_item(repo, "CLIP-9", epic_id=epic, project_id=pid["OTHER"], source="paperclip", title="clip")
    path = tmp_path / "copy.db"
    out = sqlite3.connect(path)
    repo.db._conn.backup(out)
    out.close()
    return path


def rows(db, sql, args=()):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    out = [dict(r) for r in conn.execute(sql, args)]
    conn.close()
    return out


def dec(db, code):
    return rows(db, "select d.*, t.key as task_key, p.key as project_key from decisions d "
                    "left join tasks t on t.id = d.task_id left join projects p on p.id = d.project_id "
                    "where d.reply_code = ?", (code,))[0]


def mirror(db, code):
    return rows(db, "select t.key, p.key as project, t.epic_id from tasks t join projects p on p.id = t.project_id "
                    "where t.reply_code = ?", (code,))[0]


async def test_dry_run_lists_links_and_the_rest_and_writes_nothing(make_app, client_for, tmp_path, capsys):
    db = await board(make_app, client_for, tmp_path)
    before = rows(db, "select * from decisions order by id")
    assert await lo.run(lo.parse(["--sqlite", str(db)])) == 0
    out = capsys.readouterr().out
    assert "Open decisions without a card: 4 (3 not filed by hand)" in out
    assert "Linked by today's rule: 1" in out and "D-1 -> OTHER-" in out and "tracker_key" in out
    assert "Left without a card: 2" in out
    assert "job (1): asked by a scheduled job" in out and "D-2  [worktree-gc]" in out
    assert "orca_chat (1)" in out and "D-5  [Home]" in out
    assert "D-3" not in out and "D-4" not in out
    assert rows(db, "select * from decisions order by id") == before


async def test_apply_links_with_an_undo_file_and_undo_puts_it_back(make_app, client_for, tmp_path, capsys):
    db = await board(make_app, client_for, tmp_path)
    old = dec(db, "D-1")
    assert await lo.run(lo.parse(["--sqlite", str(db), "--apply", "--out", str(tmp_path)])) == 0
    out = capsys.readouterr().out
    applied = json.loads(out.split("applied: ", 1)[1].splitlines()[0])
    assert applied == {"linked": 1, "skipped": [], "open_cardless_after": 3}
    d = dec(db, "D-1")
    assert (d["task_key"].startswith("OTHER-"), d["project_key"], d["link_how"]) == (True, "OTHER", "tracker_key")
    assert d["seq"] > old["seq"]
    (ev,) = rows(db, "select payload from decision_events where kind = 'decision.linked'")
    p = json.loads(ev["payload"])
    assert p["to"] == {"project": "OTHER", "task": d["task_key"], "link_how": "tracker_key"}
    assert p["from"] == {"project": "DEMO", "task": None, "link_how": "project"} and "LOOPBOARD-181" in p["why"]
    assert mirror(db, "D-1")["project"] == "OTHER"  # the mirror task followed its card (#54)
    for code in ("D-2", "D-3", "D-4", "D-5"):
        assert dec(db, code)["task_id"] is None, code
    # A second run finds nothing more to link.
    assert await lo.run(lo.parse(["--sqlite", str(db)])) == 0
    assert "Linked by today's rule: 0" in capsys.readouterr().out
    (undo_file,) = tmp_path.glob("link-undo-*.json")
    assert await lo.run(lo.parse(["--sqlite", str(db), "--undo", str(undo_file)])) == 0
    assert json.loads(capsys.readouterr().out) == {"undone": 1, "skipped": 0}
    back = dec(db, "D-1")
    assert (back["task_id"], back["epic_id"], back["project_key"], back["link_how"]) == (None, None, "DEMO", "project")


async def test_a_decision_that_changed_since_the_plan_is_skipped(make_app, client_for, tmp_path):
    db = await board(make_app, client_for, tmp_path)
    repo = lo.SqliteRepo(str(db))
    p = await lo.plan(repo)
    repo.conn.execute("update decisions set status = 'answered', seq = seq + 100 where reply_code = 'D-1'")
    res = await lo.apply(repo, p, now=1_800_000_100)
    assert res == {"linked": 0, "skipped": ["D-1"], "open_cardless_after": 3}
    assert dec(db, "D-1")["task_id"] is None
    assert rows(db, "select count(*) as n from decision_events where kind = 'decision.linked'")[0]["n"] == 0


def test_apply_on_live_d1_needs_an_out_dir():
    import pytest
    with pytest.raises(SystemExit):
        lo.main(["--d1", "--apply"])
