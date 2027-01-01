"""The rules ask what kind of record something is, never which product it came from (docs/rules-by-kind.md). Only
kinds.py knows today's sources by name. A name anywhere else in the code fails here, unless it is one of the words below:
settings and values that are stored, sent or typed by people."""
import ast
import re
from pathlib import Path

SRC = Path(__file__).parents[1] / "src"
NAMES = re.compile(r"(?<![a-z0-9])(orca|kanban|git ?hub|paperclip|telegram|hermes|obsidian|wiki|asks connector)(?![a-z0-9])", re.I)
STAYS = {
    # Settings of the owner's own deployment, and what /api/me says about them.
    "app.py": {"parse_paperclip_notes", "get_paperclip_notes", "get_paperclip_answers", "paperclip_notes", "paperclip_answers", "PAPERCLIP_NOTES",
               "PAPERCLIP_ANSWERS", "get_obsidian", "obsidian", "obsidian_vault", "obsidian_prefix", "OBSIDIAN_VAULT", "OBSIDIAN_PREFIX",
               "get_telegram_topic_url", "telegram_topic_url", "TELEGRAM_TOPIC_URL"},
    # The words a decision's `target` may start with: stored, and sent by the asks connector.
    "decisions.py": re.compile(r"thread\|kanban:"),
    # The queue's own route: its token scope, its reason word and its error texts carry its name.
    "routes/runners.py": {"get_paperclip_notes", "get_paperclip_answers", "only_paperclip", "only the paperclip queue takes these",
                          "only the paperclip queue lists delivered messages or one kind"},
    "runner_queue.py": {"paperclip_down"},
    "routes/card_answers.py": {"get_paperclip_answers"},
    "routes/questions.py": {"get_paperclip_notes"},
    "routes/decisions.py": {"get_paperclip_answers"},
    "routes/reads.py": {"get_paperclip_answers"},
    # A part of the Sandboxes report, as its script sends it.
    "plugins/sandboxes.py": {"paperclip"},
    # Headings and phrases agents write in their texts, which are no part of what the work is for.
    "source_text.py": re.compile(r"send\[- \]\?back|hermes ruling|kanban_"),
}


def words(tree):
    """Every name and every text in the code, but no docstring or comment."""
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            yield n.lineno, n.value
        for attr in ("id", "attr", "name", "arg", "asname"):
            if isinstance(v := getattr(n, attr, None), str):
                yield getattr(n, "lineno", 0), v


def named(text: str, path: str) -> list[str]:
    ok = STAYS.get(path, set())
    return [f"{path}:{line} {w[:80]!r}" for line, w in words(ast.parse(text)) if NAMES.search(w.replace("_", " "))
            and not (w in ok if isinstance(ok, set) else ok.search(w))]


def test_only_kinds_names_a_source():
    found = [x for f in sorted(SRC.rglob("*.py")) if (p := str(f.relative_to(SRC)).removeprefix("loopboard/")) != "kinds.py"
             for x in named(f.read_text(), p)]
    assert not found, "ask kinds.py what the record is instead of naming its source:\n" + "\n".join(found)


def test_the_check_finds_a_new_rule():
    assert named('if i["source"] == "github":\n    pass', "reads.py")
    assert named('q = "select 1 from items where source in (\'orca\', \'x\')"', "status.py")
    assert named("ORCA_ONLY = 1", "status.py") and named('ok = src.startswith("hermes-")', "decisions.py")
    assert not named('"""Orca items."""\n# github\nx = "work"', "reads.py")
