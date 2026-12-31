"""scripts/check_question_words.py finds the cards that are behind on an SQLite copy, and writes nothing to it (loopboard#121)."""
import hashlib
import importlib.util
import sqlite3
from pathlib import Path

from tests.test_decision_task_mirror import opened

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_question_words.py"
spec = importlib.util.spec_from_file_location("check_question_words", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def copied(repo, tmp_path):
    copy = tmp_path / "copy.db"
    with sqlite3.connect(copy) as to:
        repo.db._conn.backup(to)
    to.close()
    return copy


async def test_it_tells_behind_from_by_hand_and_leaves_the_file(make_app, client_for, tmp_path, capsys):
    _, repo, _ = await opened(make_app, client_for, ("D-1", "D-2", "D-3"))
    await repo.execute("update tasks set question = 'Old?' where reply_code = 'D-1'")
    await repo.execute("update tasks set question = 'Mine?' where reply_code = 'D-2'")
    await repo.execute("insert into events(at, actor, via, subject_type, subject_id, kind, payload) select 1, 'human:owner', 'api', 'task', id, "
                       "'task.updated', '{\"question\": {\"from\": \"a\", \"to\": \"Mine?\"}}' from tasks where reply_code = 'D-2'")
    copy = copied(repo, tmp_path)
    before = hashlib.sha256(copy.read_bytes()).hexdigest()
    assert await script.main([str(copy)]) == 0
    out = capsys.readouterr().out
    assert "BEHIND D-1" in out and "BY HAND, stays D-2" in out and "STILL BEHIND" not in out
    assert "3 open questions with a card. Behind in the copy: 1. Changed by hand: 1. Behind after the rule: 0." in out
    assert await script.main([str(copy), "--as-is"]) == 1
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == before


async def test_another_file_is_refused(tmp_path, capsys):
    (tmp_path / "x.db").write_bytes(b"")
    assert await script.main([str(tmp_path / "x.db")]) == 2 and "not a copy" in capsys.readouterr().err
