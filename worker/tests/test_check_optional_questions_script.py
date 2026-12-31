"""scripts/check_optional_questions.py on an SQLite copy: it passes, says what is wrong when the rule is off, and leaves the file (loopboard#122)."""
import hashlib
import importlib.util
import sys
from pathlib import Path

from loopboard import derive, reads
from tests.test_auth import NOW
from tests.test_check_question_words_script import copied
from tests.test_decision_task_mirror import ask
from tests.test_optional_questions import mirror_board, post

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("check_optional_questions", SCRIPTS / "check_optional_questions.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


async def test_it_passes_and_fails_and_writes_nothing(make_app, client_for, tmp_path, capsys, monkeypatch):
    app, repo, t = await mirror_board(make_app)
    await post(client_for, app, t, [ask("D-1", task="DEMO-2"), ask("D-2", optional=True)])
    await repo.execute("update tasks set status = 'done' where key = 'DEMO-2'")  # waits for his Confirm done
    copy = copied(repo, tmp_path)
    before = hashlib.sha256(copy.read_bytes()).hexdigest()
    assert await script.main([str(copy), "--now", str(NOW)]) == 0
    out = capsys.readouterr().out
    assert "OPTIONAL PASS" in out and "with and without 3 optional questions" in out and "D-2 DEMO-" in out
    for m in (derive, reads):
        monkeypatch.setattr(m, "only_optional", lambda *a: False)
    assert await script.main([str(copy), "--now", str(NOW)]) == 1 and "WRONG" in capsys.readouterr().out
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == before
