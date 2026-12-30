"""scripts/named_pairs.py prints every pair the rule joins from an SQLite copy, and writes nothing to it (loopboard#110)."""
import hashlib
import importlib.util
import json
import sqlite3
from pathlib import Path

from tests.test_named_issues import pair
from tests.test_on_hold import LABEL
from tests.test_reads import NOW, mk_item, mk_task

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "named_pairs.py"
spec = importlib.util.spec_from_file_location("named_pairs", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


async def test_it_lists_the_joins_the_suggestions_and_the_holds(repo, tmp_path, capsys):
    pr, issue = await pair(repo)
    await repo.execute("update items set labels = ?, waiting_on = 'human:owner' where source = 'github'", (LABEL,))
    other = await mk_task(repo, epic_id=1, summary="Later work")
    await mk_item(repo, "acme/app#9", 1, source="github", task_id=other, title="feat: after OPS-3", cat="review")
    copy = tmp_path / "copy.db"
    with sqlite3.connect(copy) as to:
        repo.db._conn.backup(to)
    to.close()
    before = hashlib.sha256(copy.read_bytes()).hexdigest()
    assert await script.main([str(copy), "--now", str(NOW), "--json", str(tmp_path / "out.json")]) == 0
    said, out = capsys.readouterr().out, json.loads((tmp_path / "out.json").read_text())
    assert "2 open pull requests. The rule joins 1 pairs and suggests 1." in said
    (j,), (s,) = out["joins"], out["suggests"]
    assert (j["issue"], j["issue_title"]) == ("OPS-3", "Size guide") and j["stays"].startswith("DEMO-1 (DEMO-E1") and j["goes_in"].startswith("DEMO-2")
    assert s["pull_request"] == "acme/app#9" and "only refer" in s["why_not"]
    assert out["on_hold"] == [{"task": "DEMO-1: pr", "on_hold": ["acme/app#1"], "still_asks": []}]
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == before


async def test_another_file_is_refused(tmp_path, capsys):
    (tmp_path / "x.db").write_bytes(b"")
    assert await script.main([str(tmp_path / "x.db")]) == 2 and "not a copy" in capsys.readouterr().err
