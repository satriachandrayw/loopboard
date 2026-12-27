"""The connector by itself: what it reads, and what it says when it cannot. How it talks to a gateway is the contract kit's part."""
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import notes
import pytest
import talk

HERE = Path(__file__).resolve().parents[1]
PAGE = """---
tags: [x]
---
# Acme

Acme sells **maps**, see [[Maps|the maps]]
and [prices](https://acme.example).

## Topics
- [[Acme - Sales]]: how `selling` goes
- [[Acme - Law]]
* [[Acme - Nowhere#part|other]] — nothing yet
"""


@pytest.fixture
def wiki(tmp_path):
    for f, text in {"projects/Acme.md": PAGE, "projects/Big Shop.md": "# Big Shop\n\nA shop.\n", "topics/Acme - Sales.md": "# S\n",
                    "deep/er/Acme - Law.md": "no", "law/Acme - Law.md": "# L\n\n## What it is\nRules, e.g. on maps. More.\n"}.items():
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(text)
    return tmp_path


def read(wiki, **projects):
    return notes.read(wiki, projects or {"Acme": "ACME", "big-shop": "SHOP", "Gone": "GONE"})


def test_what_is_read(wiki):
    records, unread, complete = read(wiki)
    assert (unread, complete) == ({}, True)
    assert records == [
        {"id": "ACME", "kind": "context", "title": "Acme", "project": "ACME", "context": {
            "page": "projects/Acme.md", "summary": "Acme sells maps, see the maps and prices.", "topics": [
                {"name": "Acme - Sales", "page": "topics/Acme - Sales.md", "line": "how selling goes"},
                {"name": "Acme - Law", "page": "law/Acme - Law.md", "line": "Rules, e.g. on maps."},
                {"name": "Acme - Nowhere", "line": "nothing yet"}]}},
        {"id": "SHOP", "kind": "context", "title": "big-shop", "project": "SHOP", "context": {"page": "projects/Big Shop.md"}}]


@pytest.mark.parametrize("which", ["projects/Acme.md", "law/Acme - Law.md"])
def test_one_note_that_cannot_be_read_is_named_and_the_others_are_read(wiki, which):
    (wiki / which).write_bytes(b"# A\n\xff")
    records, unread, complete = read(wiki)
    assert [r["id"] for r in records] == ["SHOP"] and complete
    assert unread == {"ACME": f"{Path(which).name} is not readable text"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root may read everything")
def test_a_folder_nobody_may_open_is_not_an_empty_one(wiki):
    (wiki / "law").chmod(0)
    try:
        _, unread, _ = read(wiki)
        assert unread == {"ACME": "the folder law cannot be read, so the page of a topic cannot be found"}
        (wiki / "projects").chmod(0)
        with pytest.raises(talk.SourceFailed, match="project pages cannot be read"):
            read(wiki)
    finally:
        for d in ("law", "projects"):
            (wiki / d).chmod(0o700)


def test_a_wiki_that_is_away_or_has_none_of_the_pages_is_a_failed_run(wiki):
    with pytest.raises(talk.SourceFailed):
        notes.read(wiki / "away", {"Acme": "ACME"})
    with pytest.raises(talk.SourceFailed, match="none of the project pages"):
        read(wiki, Other="OTHER")


def test_the_same_notes_have_the_same_fingerprint_and_other_ones_another(wiki):
    a, b = read(wiki)[0], read(wiki)[0]
    assert [talk.fingerprint(r) for r in a] == [talk.fingerprint(r) for r in b]
    (wiki / "law/Acme - Law.md").write_text("## What it is\nOther.\n")
    c = read(wiki)[0]
    assert talk.fingerprint(c[0]) != talk.fingerprint(a[0]) and talk.fingerprint(c[1]) == talk.fingerprint(a[1])


class Fake(talk.Gateway):
    def __init__(self, *answers):
        super().__init__("http://localhost", "k", "t/1", sleep=lambda s: None)
        self.answers, self.sent = list(answers), []

    def _post(self, body):
        self.sent.append(body["messages"])
        return self.answers.pop(0) if self.answers else (200, {"results": [{"status": "accepted", "send": []} for _ in body["messages"]]}, 0)


def go(gateway, wiki):
    return talk.run(gateway, lambda: read(wiki), every_minutes=15, clock=lambda: 1_800_000_000.0)


def test_the_same_ids_go_out_again_when_nothing_answers(wiki):
    g = Fake((0, None, 0), (503, None, 0))
    assert go(g, wiki)["outcome"] == "good"
    assert g.sent[0] == g.sent[1] == g.sent[2]


def test_a_refused_key_is_a_failed_run_and_is_not_tried_again(wiki):
    g = Fake((401, None, 0))
    r = go(g, wiki)
    assert (r["outcome"], r["reason"]) == ("failed", "the gateway refused the run (401)")
    assert [m["type"] for s in g.sent for m in s] == ["listing", "run.report"]


def test_an_unreadable_wiki_sends_only_the_report(wiki):
    (wiki / "projects").rename(wiki / "p")
    g = Fake()
    assert go(g, wiki)["outcome"] == "failed"
    assert [m["type"] for s in g.sent for m in s] == ["run.report"]


def test_one_the_gateway_sets_aside_is_named(wiki):
    asks = {"status": "accepted", "send": [{"id": "ACME", "version": 1_900_000_000_000}, {"id": "SHOP"}]}
    g = Fake((200, {"results": [asks]}, 0), (200, {"results": [{"status": "set_aside", "reason": "no"}, {"status": "accepted"}]}, 0))
    r = go(g, wiki)
    assert (r["outcome"], r["records"], r["skipped"]) == ("partly_good", 1, [{"id": "ACME", "reason": "no"}])
    assert [m["record"]["version"] for m in g.sent[1]] == [1_900_000_000_000, 1_800_000_000_000]  # never behind what is held


@pytest.mark.parametrize("config, says", [("", "path"), ('[wiki]\npath = "w"', "projects"), ('[wiki]\npath = "w"\n[wiki.projects]\nA = "a b"', "projects"),
                                          ('[wiki]\npath = "w"\n[wiki.projects]\nA = "AA"\nB = "AA"', "two pages")])
def test_wrong_settings(tmp_path, config, says):
    (tmp_path / "c.toml").write_text(config)
    r = subprocess.run([sys.executable, "-I", str(HERE / "connector"), "--config", str(tmp_path / "c.toml")], capture_output=True, text=True,
                       env={"LOOPBOARD_ADDRESS": "https://gate.example", "LOOPBOARD_KEY": "k"})
    assert r.returncode == 2 and says in json.loads(r.stdout)["error"]


def test_it_stands_alone():
    """Nothing but the standard library and its own files, so that it can be installed by copying the folder."""
    own = {p.stem for p in (HERE / "connector").glob("*.py")}
    for p in (HERE / "connector").glob("*.py"):
        for name in re.findall(r"^\s*(?:from|import) (\w+)", p.read_text(), re.M):
            assert name in own or name in sys.stdlib_module_names, f"{p.name} imports {name}"
    assert tomllib.loads((HERE / "config.example.toml").read_text())["wiki"]["projects"]


def test_the_contract_kit(tmp_path):
    r = subprocess.run([sys.executable, "-m", "contract_kit.cli", "connector", "--adapter", f"{sys.executable} kit/adapter.py", "--declaration", "connector/connector.json"],
                       cwd=HERE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
