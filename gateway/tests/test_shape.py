"""Things about the code itself."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "gateway" / "src"


def test_the_real_worker_never_loads_the_kits_test_address():
    for f in [SRC / "main.py", *(SRC / "loopboard_gateway").glob("*.py")]:
        assert not re.search(r"kit_hooks|kit_main|/kit", f.read_text()), f.name
    assert '"main": "src/main.py"' in (ROOT / "gateway" / "wrangler.jsonc").read_text()


def test_it_names_no_product():
    names = re.compile(r"orca|kanban|github|paperclip|hermes|obsidian|telegram|slack|linear|jira", re.I)
    for f in [SRC / "main.py", *(SRC / "loopboard_gateway").glob("*.py"), *(ROOT / "gateway" / "migrations").glob("*.sql")]:
        found = names.search(f.read_text())
        assert not found, f"{f.name}: {found.group()}"


def test_docs_name_every_test_of_the_failure_table():
    text = (ROOT / "docs" / "gateway.md").read_text()
    tests = (ROOT / "gateway" / "tests" / "test_failures.py").read_text()
    table = text[text.index("| What happens"):text.index("To tell a bad record")]
    named = re.findall(r"`([a-z_]{12,})`", table)
    assert len(named) > 8
    for n in named:
        if n != "not_stored":
            assert f"def test_{n}(" in tests, n
