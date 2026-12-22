"""worker/scripts/backfill_task_text.py on a local SQLite copy: dry run, apply with an undo file, undo."""
import importlib.util
import json
import sqlite3
from pathlib import Path

from loopboard.model import AUTO_DONE_WHEN

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backfill_task_text.py"
spec = importlib.util.spec_from_file_location("backfill_task_text", SCRIPT)
bf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bf)

ISSUE_URL = "https://github.com/acme/app/issues/3"
# (source, external_id, url, body, done_means) -> task (key, goal, description, done_when)
ROWS = [
    (("github-issues", "acme/app#3", ISSUE_URL, "Fix the login. It fails.\n\nDone when: a user signs in.", None),
     ("DEMO-1", None, f"Created from {ISSUE_URL}", AUTO_DONE_WHEN)),
    (("kanban", "t_1", None, None, None), ("DEMO-2", None, "Created from kanban:t_1", AUTO_DONE_WHEN)),
    (("orca", "pino#4", None, "Add retries.", "Uploads retry"),
     ("DEMO-3", "A person's goal", "Created from orca:pino#4", AUTO_DONE_WHEN)),
    (("github-issues", "acme/app#5", ISSUE_URL[:-1] + "5", "Other text.", None),
     ("DEMO-4", None, "A person's description", AUTO_DONE_WHEN)),
    (("kanban", "t_6", None, None, None), ("DEMO-5", None, "Created from kanban:t_6", AUTO_DONE_WHEN)),
]


def copy(tmp_path) -> Path:
    db = tmp_path / "copy.db"
    conn = sqlite3.connect(db)
    conn.execute("pragma synchronous = off")
    for f in sorted((SCRIPT.parents[1] / "migrations").glob("*.sql")):
        conn.executescript(f.read_text())
    conn.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
    for n, ((src, ext, url, body, dm), (key, goal, desc, dw)) in enumerate(ROWS, 1):
        conn.execute("insert into items(id, source, external_id, url, title, status_category, filing, project_id, "
                     "body, done_means, last_activity_at, created_at, updated_at) "
                     "values (?, ?, ?, ?, 't', 'todo', 'standalone', 1, ?, ?, 1, 1, 1)", (n, src, ext, url, body, dm))
        conn.execute("insert into tasks(project_id, seq, key, summary, description, done_when, goal, owner, "
                     "waiting_on, reporter, refs, origin_item_id, last_activity_at, created_at, updated_at) "
                     "values (1, ?, ?, 's', ?, ?, ?, 'o', 'agent:o', 'r', '[]', ?, 1, 1, 1)", (n, key, desc, dw, goal, n))
        conn.execute("update items set task_id = ? where id = ?", (n, n))
    conn.commit()
    conn.close()
    return db


def tasks(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    out = {r["key"]: dict(r) for r in conn.execute("select key, goal, description, done_when, text_from_source "
                                                   "from tasks")}
    conn.close()
    return out


def n_events(db):
    conn = sqlite3.connect(db)
    n = conn.execute("select count(*) from events where kind = 'task.updated'").fetchone()[0]
    conn.close()
    return n


def test_dry_run_counts_per_source_and_writes_nothing(tmp_path, capsys):
    db = copy(tmp_path)
    before = tasks(db)
    assert bf.main(["--sqlite", str(db)]) == 0
    out = capsys.readouterr().out
    assert "github-issues  candidates 1  fill 1  nothing new 0  no text 0" in out
    assert "kanban  candidates 2  fill 0  nothing new 0  no text 2" in out
    assert "orca  candidates 1  fill 1  nothing new 0  no text 0" in out
    assert "DEMO-1" in out and "Fix the login." in out
    assert tasks(db) == before and n_events(db) == 0


def test_texts_file_fills_items_without_stored_text(tmp_path, capsys):
    db = copy(tmp_path)
    texts = tmp_path / "texts.json"
    texts.write_text(json.dumps({"kanban:t_1": {"body": "## Goal\n\nTidy logs.\n\n## Done when\n\n- logs tidy"}}))
    assert bf.main(["--sqlite", str(db), "--texts", str(texts)]) == 0
    assert "kanban  candidates 2  fill 1  nothing new 0  no text 1" in capsys.readouterr().out


def test_text_that_adds_nothing_is_counted_apart(tmp_path, capsys):
    db = copy(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("update items set body = null where external_id = 'pino#4'")
    conn.execute("update tasks set done_when = 'Uploads retry' where key = 'DEMO-3'")
    conn.commit()
    conn.close()
    assert bf.main(["--sqlite", str(db)]) == 0
    assert "orca  candidates 1  fill 0  nothing new 1  no text 0" in capsys.readouterr().out


def test_an_orca_item_with_only_a_done_means_fills_the_goal_and_follows(tmp_path, capsys):
    """The 8 live Orca tasks: done when already the item's done-means, no goal. The goal comes from the
    done-means, and since every field is now the source's, the task follows it."""
    db = copy(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("update items set body = null where external_id = 'pino#4'")
    conn.execute("update tasks set goal = null, done_when = 'Uploads retry' where key = 'DEMO-3'")
    conn.commit()
    conn.close()
    assert bf.main(["--sqlite", str(db), "--apply", "--out", str(tmp_path)]) == 0
    assert "orca  candidates 1  fill 1  nothing new 0  no text 0" in capsys.readouterr().out
    assert tasks(db)["DEMO-3"] == {"key": "DEMO-3", "goal": "Uploads retry", "description": "Created from orca:pino#4",
                                   "done_when": "Uploads retry", "text_from_source": 1}


PR_URL = "https://github.com/acme/app/pull/7"


def pr_copy(tmp_path, *, issue_body="Fix the signup. It drops users.\n\nDone when: a user signs up.") -> Path:
    """The copy plus DEMO-6, made from a pull request, linked to issue acme/app#8 (and DEMO-7, a PR task with no
    linked issue)."""
    db = copy(tmp_path)
    conn = sqlite3.connect(db)
    rows = [(6, "github", "acme/app#7", PR_URL, None, 6), (7, "github-issues", "acme/app#8", ISSUE_URL[:-1] + "8",
                                                            issue_body, 6),
            (8, "github", "acme/app#9", PR_URL[:-1] + "9", None, 7)]
    for iid, src, ext, url, body, tid in rows:
        conn.execute("insert into items(id, source, external_id, url, title, status_category, filing, project_id, "
                     "body, last_activity_at, created_at, updated_at) "
                     "values (?, ?, ?, ?, 't', 'todo', 'standalone', 1, ?, 1, 1, 1)", (iid, src, ext, url, body))
    for tid, key, origin, url in ((6, "DEMO-6", 6, PR_URL), (7, "DEMO-7", 8, PR_URL[:-1] + "9")):
        conn.execute("insert into tasks(id, project_id, seq, key, summary, description, done_when, owner, waiting_on, "
                     "reporter, refs, origin_item_id, last_activity_at, created_at, updated_at) values "
                     "(?, 1, ?, ?, 's', ?, ?, 'o', 'agent:o', 'r', '[]', ?, 1, 1, 1)",
                     (tid, tid, key, f"Created from {url}", AUTO_DONE_WHEN, origin))
    for iid, tid in ((6, 6), (7, 6), (8, 7)):
        conn.execute("update items set task_id = ? where id = ?", (tid, iid))
    conn.commit()
    conn.close()
    return db


def test_a_task_made_from_a_pr_takes_its_linked_issues_text(tmp_path, capsys):
    db = pr_copy(tmp_path)
    assert bf.main(["--sqlite", str(db), "--samples", "20", "--apply", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "github  candidates 2  fill 1  nothing new 0  no text 1" in out
    assert "DEMO-6  [todo]  github-issues:acme/app#8 (linked to github:acme/app#7)" in out
    assert tasks(db)["DEMO-6"] == {"key": "DEMO-6", "goal": "Fix the signup.", "description":
                                   "Fix the signup. It drops users.", "done_when": "a user signs up.",
                                   "text_from_source": 1}
    assert tasks(db)["DEMO-7"]["goal"] is None


def test_a_prs_own_text_fills_its_task_only_without_an_issue_with_text(tmp_path, capsys):
    db = pr_copy(tmp_path)
    texts = tmp_path / "texts.json"
    texts.write_text(json.dumps({f"github:acme/app#{n}": {"body": "Adds retries. More."} for n in (7, 9)}))
    assert bf.main(["--sqlite", str(db), "--texts", str(texts), "--apply", "--out", str(tmp_path)]) == 0
    assert "github  candidates 2  fill 2  nothing new 0  no text 0" in capsys.readouterr().out
    assert (tasks(db)["DEMO-6"]["goal"], tasks(db)["DEMO-7"]["goal"]) == ("Fix the signup.", "Adds retries.")


def test_the_listing_names_every_task_that_stays_empty_and_why(tmp_path, capsys):
    db = pr_copy(tmp_path)
    assert bf.main(["--sqlite", str(db), "--all"]) == 0
    out = capsys.readouterr().out
    assert "Stays \"Created from\" only (" in out
    assert "  DEMO-7  [todo]  github:acme/app#9  a pull request with no text stored, and no linked issue that holds text" in out
    assert "  DEMO-2  [todo]  kanban:t_1  its source holds no text" in out
    assert "  DEMO-6  [todo]  -> goal: 'Fix the signup.'" in out
    assert "DEMO-6  [todo]  github" not in out.split("Stays")[1]


def test_a_task_whose_issue_gives_a_description_but_no_goal_is_not_left_empty(tmp_path, capsys):
    db = pr_copy(tmp_path, issue_body="- a list\n- only")
    assert bf.main(["--sqlite", str(db), "--all"]) == 0
    stays = capsys.readouterr().out.split("Stays")[1]
    assert "DEMO-6" not in stays and "DEMO-7" in stays


def test_apply_fills_only_default_fields_and_undo_restores(tmp_path, capsys):
    db = copy(tmp_path)
    before = tasks(db)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    assert bf.main(["--sqlite", str(db), "--apply", "--out", str(out_dir)]) == 0
    after = tasks(db)
    assert after["DEMO-1"] == {"key": "DEMO-1", "goal": "Fix the login.", "description": "Fix the login. It fails.",
                               "done_when": "a user signs in.", "text_from_source": 1}
    # A person set the goal: it stays, the defaults fill, and the source never takes the task over.
    assert after["DEMO-3"] == {"key": "DEMO-3", "goal": "A person's goal", "description": "Add retries.",
                               "done_when": "Uploads retry", "text_from_source": 0}
    for k in ("DEMO-2", "DEMO-4", "DEMO-5"):
        assert after[k] == before[k]
    assert n_events(db) == 2
    (undo,) = out_dir.glob("text-undo-*.json")
    assert bf.main(["--sqlite", str(db), "--undo", str(undo)]) == 0
    assert tasks(db) == before and n_events(db) == 4


def test_apply_skips_a_task_edited_after_the_plan(tmp_path):
    db = copy(tmp_path)
    conn = sqlite3.connect(db)
    plan = bf.asyncio.run(bf.plan(bf.SqliteRepo(db), texts={}))
    conn.execute("update tasks set description = 'Edited meanwhile' where key = 'DEMO-1'")
    conn.commit()
    conn.close()
    result = bf.asyncio.run(bf.apply(bf.SqliteRepo(db), plan, now=1))
    assert result == {"changed": 1, "skipped": 1}
    assert tasks(db)["DEMO-1"]["description"] == "Edited meanwhile"


def test_live_apply_needs_an_out_dir(tmp_path):
    import pytest

    with pytest.raises(SystemExit):
        bf.main(["--d1", "--apply"])
