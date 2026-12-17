"""The wiki connector (issue #42): a project's Context panel from its wiki hub note and topic pages."""
import json

import pytest

from loopboard_connectors import cli, wiki
from loopboard_connectors.contract import ConfigError, SourceError

HUB = """---
type: project
project: AcmeHub
updated: 2026-12-11
---

# AcmeHub

AcmeHub (acmehub.example): a **demo** photo product, run by [[Demo Agents|agents]]. Notes in `Demo/`.
It ships twice a week.

## Topics (what is true today)
Living pages, rewritten as things change.
- [[AcmeHub - Payments]]: customers pay once, before the photo is made.
- [[AcmeHub - Photo Making]] — turns one selfie into a finished photo.
- [[AcmeHub - Releases]]
- [[AcmeHub - Missing Page]]

## Designs
- [[AcmeHub Checkout - Design]]: not a topic, never copied.
"""

TOPIC_RELEASES = """---
type: topic
---

# AcmeHub - Releases

**For agents:** this page is product context.

## What it is
Every change lands on a shared branch first. Then one release moves it live, e.g. weekly.

## Why it is shaped this way
- Revenue Rp 9,999,999 from 42 customers: never copied.
"""


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "wiki"
    (root / "projects").mkdir(parents=True)
    (root / "topics").mkdir()
    (root / "projects" / "AcmeHub.md").write_text(HUB)
    (root / "topics" / "AcmeHub - Payments.md").write_text("# AcmeHub - Payments\n\n## What it is\nPay first.\n")
    (root / "topics" / "AcmeHub - Releases.md").write_text(TOPIC_RELEASES)
    (root / "notes").mkdir()
    (root / "notes" / "AcmeHub - Photo Making.md").write_text("# AcmeHub - Photo Making\n")
    return root


def test_summary_is_the_first_paragraph_under_the_title_as_plain_text():
    hub = wiki.parse_hub(HUB)
    assert hub.summary == ("AcmeHub (acmehub.example): a demo photo product, run by agents. Notes in Demo/. "
                           "It ships twice a week.")


def test_topics_are_the_wiki_links_of_the_topics_list_with_their_one_liners():
    hub = wiki.parse_hub(HUB)
    assert hub.topics == [
        ("AcmeHub - Payments", "customers pay once, before the photo is made."),
        ("AcmeHub - Photo Making", "turns one selfie into a finished photo."),
        ("AcmeHub - Releases", None),
        ("AcmeHub - Missing Page", None),
    ]


def test_a_hub_with_no_topics_section_has_no_topics():
    hub = wiki.parse_hub("# DemoTwo\n\nA demo tool.\n\n## Designs\n- [[DemoTwo - Design]]\n")
    assert hub.summary == "A demo tool."
    assert hub.topics is None


def test_a_topics_section_with_no_links_is_an_empty_list():
    hub = wiki.parse_hub("# DemoTwo\n\nA demo tool.\n\n## Topics (what is true today)\nComing soon.\n\n## Plans\n")
    assert hub.topics == []


def test_topics_list_ends_at_the_next_heading_and_takes_aliases_and_headings():
    text = ("# D\n\nS.\n\n## Topics\n- [[D - One|One]]: first.\n* [[D - Two#Why]] - second.\n"
            "  - [[D - Nested]]: an indented sub-item is not a topic.\n### Sub\n- [[D - Three]]\n")
    assert wiki.parse_hub(text).topics == [("D - One", "first."), ("D - Two", "second.")]


def test_a_long_summary_is_cut_at_a_word():
    hub = wiki.parse_hub("# D\n\n" + "word " * 400 + "\n")
    assert len(hub.summary) <= wiki.SUMMARY_MAX
    assert hub.summary.endswith("…") and "wor…" not in hub.summary


def test_fallback_line_is_the_first_sentence_of_what_it_is():
    assert wiki.what_it_is(TOPIC_RELEASES) == "Every change lands on a shared branch first."
    assert wiki.what_it_is("# T\n\n## What it is\nIt works, e.g. daily. More.\n") == "It works, e.g. daily."
    assert wiki.what_it_is("# T\n\nNo section here.\n") is None


def test_collect_maps_hubs_to_projects_and_fills_missing_one_liners(vault):
    [ctx] = wiki.collect(vault, {"AcmeHub": "DEMO"})
    assert ctx == {
        "project_key": "DEMO",
        "hub": "projects/AcmeHub.md",
        "summary": wiki.parse_hub(HUB).summary,
        "topics": [
            {"name": "AcmeHub - Payments", "path": "topics/AcmeHub - Payments.md",
             "line": "customers pay once, before the photo is made."},
            {"name": "AcmeHub - Photo Making", "path": "notes/AcmeHub - Photo Making.md",
             "line": "turns one selfie into a finished photo."},
            {"name": "AcmeHub - Releases", "path": "topics/AcmeHub - Releases.md",
             "line": "Every change lands on a shared branch first."},
            {"name": "AcmeHub - Missing Page", "path": None, "line": None},
        ],
    }


def test_collect_copies_nothing_else_from_the_notes(vault):
    sent = json.dumps(wiki.collect(vault, {"AcmeHub": "DEMO"}))
    for private in ("Revenue", "42 customers", "Checkout - Design", "never copied", "For agents"):
        assert private not in sent


def test_a_missing_hub_sends_an_empty_context(vault):
    assert wiki.collect(vault, {"NoSuchHub": "OTHER"}) == [
        {"project_key": "OTHER", "hub": None, "summary": None, "topics": []}]


def test_a_hub_without_topics_sends_its_path_only(vault):
    (vault / "projects" / "Demo Two.md").write_text("# Demo Two\n\nA demo tool.\n\n## Designs\n")
    assert wiki.collect(vault, {"demo-two": "TWO"}) == [
        {"project_key": "TWO", "hub": "projects/Demo Two.md", "summary": None, "topics": []}]


def test_topic_pages_written_later_are_picked_up(vault):
    (vault / "projects" / "Demo Two.md").write_text("# Demo Two\n\nA demo tool.\n\n## Topics\n- [[Demo Two - Ops]]\n")
    [before] = wiki.collect(vault, {"Demo Two": "TWO"})
    assert before["topics"] == [{"name": "Demo Two - Ops", "path": None, "line": None}]
    (vault / "topics" / "Demo Two - Ops.md").write_text("# Demo Two - Ops\n\n## What it is\nIt runs at night.\n")
    [after] = wiki.collect(vault, {"Demo Two": "TWO"})
    assert after["topics"] == [{"name": "Demo Two - Ops", "path": "topics/Demo Two - Ops.md",
                                "line": "It runs at night."}]


def test_two_hubs_for_one_project_is_a_config_error(vault):
    with pytest.raises(ConfigError):
        wiki.collect(vault, {"AcmeHub": "DEMO", "Other": "DEMO"})


def test_a_missing_wiki_folder_is_a_source_error(tmp_path):
    with pytest.raises(SourceError):
        wiki.collect(tmp_path / "nope", {"AcmeHub": "DEMO"})


def _config(tmp_path, vault, extra=""):
    p = tmp_path / "wiki.toml"
    p.write_text(f'[loopboard]\nurl = "http://localhost:8811"\ntoken_env = "LB_TOKEN"\n\n'
                 f'[wiki]\npath = "{vault}"\n{extra}\n[wiki.projects]\nAcmeHub = "DEMO"\n')
    return p


def test_cli_posts_contexts_to_ingest_with_no_items(tmp_path, vault, capsys):
    sent = []

    def post(url, body, headers):
        sent.append((url, json.loads(body), headers))
        return {"accepted": 0, "contexts": 1}

    rc = cli.main(["sync", "wiki", "--config", str(_config(tmp_path, vault))], env={"LB_TOKEN": "t"}, post=post)
    assert rc == 0
    [(url, body, headers)] = sent
    assert url == "http://localhost:8811/api/ingest"
    assert body["source"] == "wiki" and body["items"] == []
    assert [c["project_key"] for c in body["contexts"]] == ["DEMO"]
    assert headers["User-Agent"].startswith("loopboard-connectors/")
    out = json.loads(capsys.readouterr().out)
    assert out == {"connector": "wiki", "collected": 1, "with_topics": 1, "topics": 4, "no_hub": [],
                   "contexts": 1, "posts": 1, "dry_run": False}


def test_cli_dry_run_posts_nothing_and_needs_no_token(tmp_path, vault, capsys):
    rc = cli.main(["sync", "wiki", "--config", str(_config(tmp_path, vault)), "--dry-run"], env={},
                  post=lambda *a: pytest.fail("posted"))
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True


def test_cli_needs_a_projects_map(tmp_path, vault, capsys):
    p = tmp_path / "wiki.toml"
    p.write_text(f'[loopboard]\nurl = "http://localhost:8811"\ntoken_env = "T"\n[wiki]\npath = "{vault}"\n')
    assert cli.main(["sync", "wiki", "--config", str(p), "--dry-run"], env={}) == 2
    assert "wiki.projects" in json.loads(capsys.readouterr().out)["error"]


def test_cli_relative_wiki_path_is_from_the_config_file(tmp_path, vault, capsys):
    rc = cli.main(["sync", "wiki", "--config", str(_config(tmp_path, "wiki")), "--dry-run"], env={})
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["collected"] == 1
