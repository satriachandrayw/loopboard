"""worker/scripts/rewrite_text.py: proposals in the writing standard (goal, description, done when, one check at
the end) that keep every fact once and add none, no longer than the old text, a dry run with a side-by-side file,
and apply with an undo file on a local SQLite copy."""
import asyncio
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from loopboard.model import AUTO_DONE_WHEN

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rewrite_text.py"
spec = importlib.util.spec_from_file_location("rewrite_text", SCRIPT)
rw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rw)

OLD = {
    "goal": None,
    "description": ("## Summary\nExports never delete their temp folder. Each export writes `export-cache-*` (about 72 MB) "
                    "into `$TMPDIR`; on 3 Jan 2026 the disk of Acme's build host fell to 6.6 MB free.\n\n"
                    "## Proposed change\n- delete the folder in a `finally` after each export\n"
                    "- see https://example.com/runbook and DEMO-12"),
    "done_when": "- Exporting 3 times leaves at most 1 folder (tested).\n- A failed export also cleans up.",
}
GOOD = {
    "goal": "Exports stop filling the build host's disk.",
    "description": ("Each export leaves an `export-cache-*` folder of about 72 MB in `$TMPDIR`. On 3 Jan 2026 Acme's "
                    "build host fell to 6.6 MB free. Exports will delete it in a `finally`."),
    "done_when": ["Exporting 3 times leaves at most 1 folder (tested).", "A failed export also cleans up."],
    "check": None,
    "details": ["Runbook: https://example.com/runbook", "Related: DEMO-12"],
    "unsure": None,
}


def times(reply, n=4):
    """The same reply for every attempt (one draft and three retries)."""
    return [reply] * n


class FakeModel:
    """Answers each call with the next reply; records the messages it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, messages):
        self.calls.append(messages)
        reply = self.replies.pop(0)
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return text, {"prompt_tokens": 1000, "completion_tokens": 300}


EPIC_TEXT = OLD["description"] + "\n\nDone when:\n" + OLD["done_when"]


def task_row(**kw):
    return {"kind": "task", "id": 1, "key": "DEMO-1", "project_key": "DEMO", "title": "Clean up export folders",
            "text_from_source": 0, **OLD, **kw}


# --- facts ---

def test_facts_finds_links_codes_numbers_and_names():
    f = rw.facts(OLD["description"] + "\n" + OLD["done_when"])
    assert f["link"] == ["https://example.com/runbook"]
    assert {"export-cache-*", "$TMPDIR", "finally", "DEMO-12"} <= set(f["code"])
    assert {"72", "3", "2026", "6.6", "1"} <= set(f["number"])
    assert {"Jan", "Acme's"} <= set(f["name"])
    # headings and sentence openings are not names
    assert "Summary" not in f["name"] and "Exports" not in f["name"]


def test_check_reports_missing_and_added_facts():
    old = "Fix PR #12 by 3 Jan for Acme; see https://example.com/a."
    new = "Fix PR #12 for Acme by 4 Jan; see https://example.com/b."
    out = rw.check(old, new)
    assert out["missing"] == ["https://example.com/a", "3", "3 … Jan"]
    assert out["added"] == ["https://example.com/b", "4"]


def test_names_and_codes_match_case_and_markup_loosely_only_for_names():
    assert rw.check("Ask **Ada** about `send_body`.", "Ask ada about send_body.")["missing"] == []
    assert rw.check("Run `npm test`.", "Run npm tests.")["missing"] == ["npm test"]


# --- proposals ---

def test_a_good_reply_becomes_the_proposal():
    model = FakeModel(GOOD)
    p = rw.propose(task_row(), model)
    assert p["status"] == "change" and len(model.calls) == 1
    assert p["new"]["goal"] == GOOD["goal"]
    assert p["new"]["description"] == GOOD["description"] + (
        "\n\nDetails:\n- Runbook: https://example.com/runbook\n- Related: DEMO-12")
    assert p["new"]["done_when"] == ("- Exporting 3 times leaves at most 1 folder (tested).\n"
                                     "- A failed export also cleans up.")
    assert p["missing"] == [] and p["added"] == [] and p["standard"] == ["check: missing"]  # none named: flagged
    assert p["usage"] == {"prompt_tokens": 1000, "completion_tokens": 300, "calls": 1,
                          "judge_prompt_tokens": 0, "judge_completion_tokens": 0}


def test_a_dropped_fact_is_asked_for_again():
    first = {**GOOD, "details": ["Related: DEMO-12"]}  # drops the runbook link
    model = FakeModel(first, GOOD)
    p = rw.propose(task_row(), model)
    assert len(model.calls) == 2 and "https://example.com/runbook" in model.calls[1][-1]["content"]
    assert p["status"] == "change" and p["kept_lines"] == []


def test_a_fact_still_dropped_keeps_its_old_sentence_once():
    first = {**GOOD, "details": ["Related: DEMO-12"]}
    p = rw.propose(task_row(), FakeModel(*times(first)))
    assert p["status"] == "change" and p["missing"] == []
    assert p["kept_lines"] == ["see https://example.com/runbook and DEMO-12"]
    # the kept sentence holds DEMO-12 too, so the model's "Related: DEMO-12" line goes: each fact once
    assert p["new"]["description"].endswith("Details:\n- see https://example.com/runbook and DEMO-12")


def test_a_format_problem_is_asked_for_again():
    first = {**GOOD, "description": "Exports never delete their folder."}  # one sentence: off the standard
    model = FakeModel(first, GOOD)
    p = rw.propose(task_row(), model)
    assert len(model.calls) == 2 and "fewer than 2 sentences" in model.calls[1][-1]["content"]
    assert p["status"] == "change" and p["new"]["description"].startswith(GOOD["description"])


def test_an_added_fact_is_never_proposed():
    invented = {**GOOD, "goal": "Exports stop filling the disk by 9 Feb."}
    p = rw.propose(task_row(), FakeModel(*times(invented)))
    assert p["status"] == "kept" and p["new"] == p["old"]
    assert p["added"] == ["Feb", "9"] or p["added"] == ["9", "Feb"]


def test_fields_the_text_does_not_support_stay_as_they_are():
    reply = {**GOOD, "goal": None, "done_when": None}
    row = task_row(goal="A person's goal.", done_when=AUTO_DONE_WHEN,
                   description=OLD["description"] + "\n" + OLD["done_when"])
    p = rw.propose(row, FakeModel(*times(reply)))
    assert p["new"]["goal"] == "A person's goal." and p["new"]["done_when"] == AUTO_DONE_WHEN


def test_text_in_the_standard_and_rows_without_text_call_no_model():
    fine = task_row(goal="Owners see which exports failed.",
                    description="Exports fail silently today. This lists the failed ones on the dashboard.",
                    done_when="- A failed export shows on the dashboard.\n- Each row links to its log.\n"
                              "Check: fail one export and open the dashboard.")
    model = FakeModel()
    assert rw.propose(fine, model)["status"] == "fine"
    empty = task_row(goal=None, description="Created from https://github.com/acme/app/pull/1", done_when=AUTO_DONE_WHEN)
    assert rw.propose(empty, model)["status"] == "no_text"
    assert model.calls == []


def test_a_reply_that_is_not_json_keeps_the_old_text():
    p = rw.propose(task_row(), FakeModel("Sorry, I can't.", "Still no.", "No.", "No again."))
    assert p["status"] == "kept" and p["new"] == p["old"] and "not JSON" in p["error"]


def test_a_failed_model_call_keeps_the_old_text_and_the_run_goes_on():
    def broken(messages):
        raise RuntimeError("model HTTP 429: capacity")
    p = rw.propose(task_row(), broken)
    assert p["status"] == "kept" and p["new"] == p["old"] and p["error"] == "model call failed: model HTTP 429: capacity"


def test_limits_are_kept():
    long_goal = {**GOOD, "goal": "Exports " + "really " * 30 + "stop filling the disk."}
    p = rw.propose(task_row(), FakeModel(*times(long_goal)))
    assert p["status"] == "kept" and "goal over 100 characters" in p["error"]


def test_an_epic_is_one_field_goal_first():
    row = {"kind": "epic", "id": 2, "key": "DEMO-E1", "project_key": "DEMO", "title": "Export clean-up",
           "goal": EPIC_TEXT}
    p = rw.propose(row, FakeModel(GOOD))
    assert p["status"] == "change"
    assert p["new"]["goal"] == (GOOD["goal"] + "\n\n" + GOOD["description"] + "\n\nDone when:\n"
                                "- Exporting 3 times leaves at most 1 folder (tested).\n- A failed export also cleans up."
                                "\n\nDetails:\n- Runbook: https://example.com/runbook\n- Related: DEMO-12")


def test_an_epic_goal_over_95_characters_is_kept_and_the_prompt_says_95():
    long = "Shoppers see their delivery date on the cart page before they pay, so far fewer orders get cancelled."
    row = {"kind": "epic", "id": 2, "key": "DEMO-E1", "project_key": "DEMO", "title": "Export clean-up",
           "goal": EPIC_TEXT}
    model = FakeModel(*times({**GOOD, "goal": long}))
    p = rw.propose(row, model)
    assert p["status"] == "kept" and "goal over 95 characters" in p["error"]
    assert "at most 15 words and 95 characters" in model.calls[0][0]["content"]
    task_model = FakeModel(GOOD)
    rw.propose(task_row(), task_model)
    assert "at most 15 words and 100 characters" in task_model.calls[0][0]["content"]


def test_the_prompt_carries_the_standard_and_the_old_text():
    model = FakeModel(GOOD)
    rw.propose(task_row(), model)
    system, user = model.calls[0][0]["content"], model.calls[0][1]["content"]
    assert "Never add a fact" in system and "2 to 5 short sentences" in system
    assert json.loads(user)["description"] == OLD["description"]


# --- side by side, counts ---

def test_side_by_side_puts_old_next_to_new():
    p = rw.propose(task_row(), FakeModel(GOOD))
    md = rw.side_by_side({"proposals": [p]})
    assert "## DEMO-1 · task · DEMO" in md
    assert "**Goal**" in md and "Before:" in md and "After:" in md and GOOD["goal"] in md


def test_counts_split_board_owned_and_source_fed():
    rows = [task_row(), task_row(key="DEMO-2", text_from_source=1),
            task_row(key="DEMO-3", goal=None, description="Created from kanban:t_1", done_when=AUTO_DONE_WHEN),
            {"kind": "epic", "key": "DEMO-E1", "goal": "Owners see which exports failed."}]
    usage = {"rows": 2, "calls": 5, "prompt_tokens": 4000, "completion_tokens": 1000, "seconds": 20.0}
    c = rw.counts(rows, usage=usage, price=(0.3, 1.2), workers=2)
    assert c["task"] == {"open": 3, "fine": 0, "no_text": 1, "would_change": 2, "source_fed": 1, "board_owned": 1}
    assert c["epic"] == {"open": 1, "fine": 1, "no_text": 0, "would_change": 0, "source_fed": 0, "board_owned": 0}
    assert c["rows_for_model"] == 2 and c["model_calls"] == 5
    assert c["cost_usd"] == pytest.approx(2 * (2000 * 0.3 + 500 * 1.2) / 1e6)
    assert c["minutes"] == pytest.approx(2 * 10.0 / 2 / 60)


# --- apply and undo on a SQLite copy ---

def copy(tmp_path) -> Path:
    db = tmp_path / "copy.db"
    conn = sqlite3.connect(db)
    for f in sorted((SCRIPT.parents[1] / "migrations").glob("*.sql")):
        conn.executescript(f.read_text())
    conn.execute("insert into projects(key, name, created_at) values ('DEMO', 'Demo', 1)")
    conn.execute("insert into epics(project_id, seq, key, title, goal, manual_column, board_column, stage, "
                 "waiting_on, last_activity_at, created_at, updated_at) values (1, 1, 'DEMO-E1', 'Export clean-up', ?, "
                 "'todo', 'todo', 'build', 'agent:a', 1, 1, 1)", (EPIC_TEXT,))
    for n, tfs in ((1, 0), (2, 1), (3, 0)):
        conn.execute("insert into tasks(project_id, seq, key, summary, description, done_when, goal, owner, "
                     "waiting_on, reporter, refs, text_from_source, last_activity_at, created_at, updated_at) "
                     "values (1, ?, ?, 's', ?, ?, null, 'o', 'agent:o', 'r', '[]', ?, 1, 1, 1)",
                     (n, f"DEMO-{n}", OLD["description"], OLD["done_when"], tfs))
    conn.commit()
    conn.close()
    return db


def rows(db, table="tasks"):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    out = {r["key"]: dict(r) for r in conn.execute(f"select * from {table}")}
    conn.close()
    return out


def events(db):
    conn = sqlite3.connect(db)
    out = conn.execute("select subject_type, kind, payload from events").fetchall()
    conn.close()
    return out


async def _plan(db, keys, model):
    repo = rw.SqliteRepo(str(db))
    return await rw.plan(repo, keys=keys, ask=model)


def test_dry_run_writes_nothing_and_apply_writes_with_an_undo_file(tmp_path):
    db = copy(tmp_path)
    before = rows(db)
    p = asyncio.run(_plan(db, ["DEMO-1", "DEMO-2", "DEMO-3", "DEMO-E1"], FakeModel(GOOD, GOOD, GOOD, GOOD)))
    assert rows(db) == before and events(db) == []
    assert [x["key"] for x in p["proposals"]] == ["DEMO-E1", "DEMO-1", "DEMO-2", "DEMO-3"]
    assert next(x for x in p["proposals"] if x["key"] == "DEMO-2")["source_fed"] is True
    # someone edits DEMO-3 between the dry run and the apply: it is skipped, not overwritten
    conn = sqlite3.connect(db)
    conn.execute("update tasks set description = 'Edited by a person.' where key = 'DEMO-3'")
    conn.commit()
    conn.close()
    repo = rw.SqliteRepo(str(db))
    out = asyncio.run(rw.apply(repo, p, out=tmp_path, now=50))
    assert out["changed"] == 3 and out["skipped_edited"] == 1 and out["stopped_following_source"] == 1
    assert Path(out["undo_file"]).exists() and Path(out["undo_file"]).parent == tmp_path
    after = rows(db)
    assert after["DEMO-1"]["goal"] == GOOD["goal"] and after["DEMO-1"]["text_from_source"] == 0
    # source-fed: the rewrite is stored and the task stops following its source, as a person's edit does
    assert after["DEMO-2"]["goal"] == GOOD["goal"] and after["DEMO-2"]["text_from_source"] == 0
    assert after["DEMO-3"]["description"] == "Edited by a person."
    assert rows(db, "epics")["DEMO-E1"]["goal"].startswith(GOOD["goal"] + "\n\n")
    kinds = sorted((s, k) for s, k, _ in events(db))
    assert kinds == [("epic", "epic.updated"), ("task", "task.updated"), ("task", "task.updated")]
    payloads = [json.loads(pl) for s, _, pl in events(db) if s == "task"]
    assert payloads[0]["goal"] == {"from": None, "to": GOOD["goal"]} and payloads[0]["via_script"] == "rewrite_text"
    assert "text_from_source" not in payloads[0] and payloads[1]["text_from_source"] == {"from": 1, "to": 0}
    # one command undoes it, the following of the source too
    undone = asyncio.run(rw.undo(repo, json.loads(Path(out["undo_file"]).read_text()), now=60))
    assert undone == {"restored": 3, "skipped": 0}
    final = rows(db)
    assert final["DEMO-1"]["goal"] is None and final["DEMO-1"]["description"] == OLD["description"]
    assert final["DEMO-2"]["description"] == OLD["description"] and final["DEMO-2"]["text_from_source"] == 1
    assert rows(db, "epics")["DEMO-E1"]["goal"] == EPIC_TEXT


def test_model_client_sends_a_user_agent(monkeypatch):
    seen = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1}}).encode()

    def fake_urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        seen["url"] = req.full_url
        return Resp()

    monkeypatch.setattr(rw.urllib.request, "urlopen", fake_urlopen)
    client = rw.ModelClient("https://ai.example.com/v1", "k", "m")
    assert client([{"role": "user", "content": "x"}]) == ("{}", {"prompt_tokens": 1})
    assert seen["ua"] == rw.USER_AGENT and seen["ua"].startswith("loopboard-rewrite-text/")
    assert seen["url"] == "https://ai.example.com/v1/chat/completions"


def test_model_hyphens_and_quotes_become_plain():
    reply = {**GOOD, "goal": "Exports stop filling the build host\u2019s disk.",
             "done_when": ["Exporting 3 times leaves at most 1 folder (tested).",
                           "A failed export also cleans\u2011up."]}
    p = rw.propose(task_row(), FakeModel(reply))
    assert p["new"]["goal"] == "Exports stop filling the build host's disk."
    assert p["new"]["done_when"].endswith("- A failed export also cleans-up.")


def test_heading_and_list_numbering_are_not_facts():
    f = rw.facts("## 1. Summary\nText with 72 MB.\n\n2) Second step\n3. Third step on 4 Jan")
    assert f["number"] == ["72", "4"]


def test_done_when_over_the_limit_moves_its_last_outcomes_to_details():
    long = [f"Outcome number {n} holds for every export of the build host and its log" for n in range(1, 6)]
    old = task_row(done_when="- " + "\n- ".join(long))
    reply = {**GOOD, "done_when": long}
    p = rw.propose(old, FakeModel(*times(reply)))
    assert p["status"] == "change" and len(p["new"]["done_when"]) <= 300
    kept = p["new"]["done_when"].split("\n")
    moved = long[len(kept):]
    assert moved and all(f"- Also done when: {m}" in p["new"]["description"] for m in moved)


def test_a_rejected_draft_is_kept_for_review():
    invented = {**GOOD, "goal": "Exports stop filling the disk by 9 Feb."}
    p = rw.propose(task_row(), FakeModel(*times(invented)))
    assert p["status"] == "kept" and p["draft"]["goal"] == "Exports stop filling the disk by 9 Feb."
    md = rw.side_by_side({"proposals": [p]})
    assert "Rejected draft" in md and "9 Feb" in md


def test_the_prompt_asks_not_to_repeat_the_title_and_to_finish_a_cut_goal():
    model = FakeModel(GOOD)
    rw.propose(task_row(), model)
    system = model.calls[0][0]["content"]
    assert "Do not repeat the title" in system and "cut off" in system


def test_codes_with_digits_are_codes_not_names():
    f = rw.facts("Orders GNT-3HYA5B and 3HYA5B, R3PB4Q; prices from Rp4.9k to Rp16.9k on foo-Bar.")
    assert {"GNT-3HYA5B", "3HYA5B", "R3PB4Q"} <= set(f["code"])
    assert {"4.9", "16.9"} <= set(f["number"])
    assert f["name"] == []


def test_no_criteria_are_written_when_the_old_text_has_no_checks():
    # criteria the old text never states would be invented: the field stays as it is
    row = task_row(done_when=AUTO_DONE_WHEN, description=OLD["description"])
    p = rw.propose(row, FakeModel(GOOD))
    assert p["new"]["done_when"] == AUTO_DONE_WHEN
    epic = {"kind": "epic", "id": 2, "key": "DEMO-E1", "project_key": "DEMO", "title": "Export clean-up",
            "goal": OLD["description"]}
    p = rw.propose(epic, FakeModel(GOOD))
    assert "Done when:" not in p["new"]["goal"] and "Check:" not in p["new"]["goal"]


def test_a_done_when_written_in_the_description_counts():
    row = task_row(done_when=AUTO_DONE_WHEN, description=OLD["description"] + "\n\nDone when:\n" + OLD["done_when"])
    assert rw.has_checks(row)
    p = rw.propose(row, FakeModel(GOOD))
    assert p["new"]["done_when"].startswith("- Exporting 3 times")


def test_a_kept_line_comes_from_the_description_before_a_cut_goal():
    row = task_row(goal="Exports of DEMO-12 never delete their…")
    first = {**GOOD, "details": ["Runbook: https://example.com/runbook"]}  # drops DEMO-12
    p = rw.propose(row, FakeModel(*times(first)))
    assert p["kept_lines"] == ["see https://example.com/runbook and DEMO-12"]


def test_a_kept_line_is_never_a_heading_and_loses_bold_marks():
    old = "## 2. Contacts\n- **Owner:** Ada.\n\nClicks come at positions 2-6 in **Search**."
    assert rw.kept_lines(["2"], old) == ["Clicks come at positions 2-6 in Search."]
    assert rw.kept_lines(["Ada"], old) == ["Owner: Ada."]


# --- the second read: statements the old text does not support ---

def test_a_rewrite_the_judge_finds_unsupported_is_fixed_or_held():
    drift = {**GOOD, "description": GOOD["description"] + " Owners asked for this fix."}
    judge = FakeModel({"unsupported": ["Owners asked for this fix."]}, {"unsupported": []})
    model = FakeModel(drift, GOOD)
    p = rw.propose(task_row(), model, judge=judge)
    assert len(model.calls) == 2 and "Owners asked for this fix." in model.calls[1][-1]["content"]
    assert p["status"] == "change" and p["unsupported"] == []
    assert p["usage"]["calls"] == 4  # two drafts, two reads


def test_a_rewrite_still_unsupported_is_held_for_review_not_proposed():
    drift = {**GOOD, "description": GOOD["description"] + " Owners asked for this fix."}
    judge = FakeModel({"unsupported": ["Owners asked for this fix."]}, {"unsupported": ["Owners asked for this fix."]})
    judge = FakeModel(*times({"unsupported": ["Owners asked for this fix."]}))
    p = rw.propose(task_row(), FakeModel(*times(drift)), judge=judge)
    assert p["status"] == "check" and p["new"] == p["old"]
    assert p["unsupported"] == ["Owners asked for this fix."] and "Owners asked for this fix." in p["draft"]["description"]
    md = rw.side_by_side({"proposals": [p]})
    assert "Held for review" in md and "Owners asked for this fix." in md


def test_the_judge_sees_the_old_and_the_new_text():
    judge = FakeModel({"unsupported": []})
    rw.propose(task_row(), FakeModel(GOOD), judge=judge)
    sent = judge.calls[0][-1]["content"]
    assert OLD["description"] in sent and GOOD["goal"] in sent
    assert "OLD does not say it" in judge.calls[0][0]["content"]


def test_a_held_draft_keeps_the_old_lines_of_its_dropped_facts():
    drift = {**GOOD, "details": ["Related: DEMO-12"], "description": GOOD["description"] + " Owners asked for it."}
    judge = FakeModel(*times({"unsupported": ["Owners asked for it."]}))
    p = rw.propose(task_row(), FakeModel(*times(drift)), judge=judge)
    assert p["status"] == "check" and p["new"] == p["old"]
    assert p["draft"]["description"].endswith("- see https://example.com/runbook and DEMO-12")


def test_a_label_word_before_a_colon_is_a_name_even_when_it_opens_a_sentence():
    # "Wiki: ADR-1 ..." says where the record lives; dropping "Wiki" loses that
    f = rw.facts("Next step is the take. Wiki: ADR-1 voice notes.\nStatus: draft.")
    assert {"Wiki", "Status"} <= set(f["name"]) and "Next" not in f["name"]
    assert rw.check("Next step. Wiki: ADR-1.", "The next step. ADR-1.")["missing"] == ["Wiki"]


def test_every_epic_rewrite_is_board_owned():
    rows = [{"kind": "epic", "key": "DEMO-E1", "goal": "Ship it. Then tell the owner about it in the weekly note."}]
    c = rw.counts(rows, usage=None, price=(0, 0))
    assert c["epic"]["would_change"] == 1 and c["epic"]["board_owned"] == 1


# --- round 2: the one check, each fact once, Details capped, never longer ---

def test_a_named_check_becomes_the_labelled_last_line():
    reply = {**GOOD, "check": "Check: export 3 times and count the folders (tested)."}
    p = rw.propose(task_row(), FakeModel(reply))
    assert p["new"]["done_when"].endswith("\nCheck: export 3 times and count the folders (tested).")
    assert p["standard"] == []


def test_no_done_when_means_no_check_either():
    row = task_row(done_when=AUTO_DONE_WHEN, description=OLD["description"])
    p = rw.propose(row, FakeModel(*times({**GOOD, "check": "Run the export tests."})))
    assert p["new"]["done_when"] == AUTO_DONE_WHEN


def test_details_that_repeat_the_text_above_or_each_other_go():
    main = "Exports leave a 72 MB folder in `$TMPDIR` on Acme's host."
    details = ["Folder size: about 72 MB in `$TMPDIR`.", "Runbook: https://example.com/runbook",
               "See https://example.com/runbook", "Runbook https://example.com/runbook and DEMO-12",
               "Exports leave a folder on the host."]
    assert rw.dedupe_details(details, main) == ["Runbook https://example.com/runbook and DEMO-12"]


def test_a_kept_old_sentence_wins_over_a_model_line_with_fewer_facts():
    out = rw.dedupe_details(["Related: DEMO-12"], "Goal.", kept=["see https://example.com/runbook and DEMO-12"])
    assert out == ["see https://example.com/runbook and DEMO-12"]


def test_too_many_details_hold_the_draft_for_review_not_cut():
    many = {**GOOD, "details": GOOD["details"] + [f"Step {n}: `step_{n}.sh`" for n in range(1, 7)]}
    row = task_row(description=OLD["description"] + "\n" + "\n".join(f"- Step {n}: `step_{n}.sh`" for n in range(1, 7)))
    model = FakeModel(*times(many))
    p = rw.propose(row, model)
    assert "at most 6" in model.calls[1][-1]["content"]
    assert p["status"] == "check" and p["new"] == p["old"] and any("at most 6" in x for x in p["shape"])
    assert len(rw.details_of("task", p["draft"])) == 8  # held whole: nothing is dropped


def test_a_card_longer_than_the_old_text_is_asked_shorter_then_held():
    wordy = {**GOOD, "description": GOOD["description"] + " " + "Each export will keep working as it does today. " * 6}
    model = FakeModel(*times(wordy))
    p = rw.propose(task_row(), model)
    assert "Make it at most" in model.calls[1][-1]["content"]
    assert p["status"] == "check" and any("characters; the old text is" in x for x in p["shape"])


def test_a_missing_part_of_the_old_text_may_add_length():
    # the old text had no goal: the new goal does not count against the old length
    old = {"goal": None, "description": "x" * 50, "done_when": "- y"}
    new = {"goal": "A goal of twenty chars", "description": "x" * 50, "done_when": "- y"}
    assert rw.length_cap("task", old, new) == len("x" * 50 + " y") + len("A goal of twenty chars")


def test_a_fact_said_twice_is_asked_once():
    twice = {**GOOD, "details": ["Runbook: https://example.com/runbook", "Related: DEMO-12", "Disk: 6.6 MB free"]}
    assert rw.repeated_facts("Disk fell to 6.6 MB.\nDetails:\n- Disk: 6.6 MB free\n- Related: DEMO-12") == ["6.6"]
    model = FakeModel(twice)
    p = rw.propose(task_row(), model)
    assert p["status"] == "change" and "6.6 MB free" not in p["new"]["description"].split("Details:")[1]


def test_repeated_lines_counts_lines_said_twice():
    assert rw.repeated_lines("A.\n- B one\nDetails:\n- b one\n- C") == ["b one"]
    assert rw.repeated_lines("A.\n- B\n- C") == []


def test_a_fact_inside_a_longer_code_is_not_said_twice():
    text = "Bundles go to each Reel's own `work/tmp`.\nDetails:\n- `w52-tue/work/tmp` held 209 bundles."
    assert rw.repeated_facts(text) == []


def test_length_is_reading_length_without_labels_bullets_and_markup():
    # structure (Done when:, Check:, Details:, bullets, headings, bold) is not length a reader pays for
    old = "## Plan\n**Ship** the export fix."
    new = "Ship the export fix.\n\nDone when:\n- Shipped.\nCheck: open it."
    assert rw.reading_length(old) == len("Plan Ship the export fix.")
    assert rw.reading_length(new) == len("Ship the export fix. Shipped. open it.")


def test_long_details_lines_are_asked_shorter_but_do_not_hold_the_draft():
    long_line = "Runbook https://example.com/runbook and DEMO-12 " + "with every step written out " * 5
    reply = {**GOOD, "details": [long_line.strip()]}
    p = rw.propose(task_row(description=OLD["description"] + " " + "with every step written out " * 5),
                   FakeModel(*times(reply)))
    assert p["status"] == "change"


def test_a_details_line_with_no_facts_that_repeats_another_details_line_goes():
    details = ["Needs: frame sampling for videos (first, last and each caption change) and image inputs bound into "
               "the review sandbox.",
               "Frame sampling grabs first, last and each caption change for videos.",
               "Image inputs are bound into the review sandbox."]
    assert rw.dedupe_details(details, "A goal.") == details[:1]


def test_the_second_read_counts_its_own_tokens_and_cost():
    p = rw.propose(task_row(), FakeModel(GOOD), judge=FakeModel({"unsupported": []}))
    assert p["usage"]["calls"] == 2 and p["usage"]["prompt_tokens"] == 1000 and p["usage"]["judge_prompt_tokens"] == 1000
    usage = rw.usage_of({"proposals": [p]})
    assert usage["judge_completion_tokens"] == 300
    c = rw.counts([task_row()], usage={**usage, "seconds": 10.0}, price=(1.0, 2.0), judge_price=(3.0, 4.0))
    assert c["cost_usd"] == pytest.approx((1000 * 1.0 + 300 * 2.0 + 1000 * 3.0 + 300 * 4.0) / 1e6)


def test_the_second_read_is_line_by_line_and_knows_merges():
    system = rw.judge_messages("old", "new", "title")[0]["content"]
    assert "line by line" in system and "merged" in system and "Check line" in system


def test_a_date_on_several_events_is_not_a_repeated_fact():
    assert rw.repeated_facts("Readout on 21 Nov 2026.\nDetails:\n- Decided on 21 Nov.\n- Logging added 21 Nov.") == []


def test_a_number_repeats_only_with_the_same_word_after_it():
    assert rw.repeated_facts("Buyers: 16% want a pack.\nDetails:\n- 16% repeat-buyer rate.") == []
    assert rw.repeated_facts("It held 209 bundles.\nDetails:\n- Baseline: 209 bundles in one folder.") == ["209"]


def test_lowercase_versions_are_codes():
    assert {"v3", "w52"} <= set(rw.facts("Eleven v3 tags; the w52 folder.")["code"])
    assert rw.repeated_facts("Uses Eleven v3.\nDetails:\n- Eleven v3 custom voice.") == ["v3"]


def test_an_empty_reply_is_asked_again_from_the_start():
    model = FakeModel("", GOOD)
    p = rw.propose(task_row(), model)
    assert p["status"] == "change" and len(model.calls) == 2
    assert len(model.calls[1]) == 2  # the first prompt again, not a conversation with an empty answer


def test_a_kept_old_sentence_is_cut_to_the_clause_that_holds_the_dropped_fact():
    old = ("Each render writes a `bundle-*` folder (about 72 MB) into `$TMPDIR`, and the Reel workers set TMPDIR to "
           "each Reel's own `work/tmp`, which the nightly sweep does not cover.")
    assert rw.kept_lines(["work/tmp"], old) == ["the Reel workers set TMPDIR to each Reel's own `work/tmp`"]
    assert rw.kept_lines(["72"], old) == ["Each render writes a `bundle-*` folder (about 72 MB) into `$TMPDIR`"]


def test_a_details_line_that_repeats_the_kept_done_when_goes():
    reply = {**GOOD, "done_when": None, "details": GOOD["details"] + ["Exporting 3 times leaves at most 1 folder (tested)."]}
    p = rw.propose(task_row(), FakeModel(reply))
    assert "Exporting 3 times" not in p["new"]["description"]
    assert p["new"]["done_when"] == OLD["done_when"]


def test_a_hyphenated_name_is_its_capitalised_part():
    f = rw.facts("Move delivery from PDF-first to app-first, see the Style-buddy research.")
    assert "PDF" in f["name"] and "Style" in f["name"] and "PDF-first" not in f["name"]


def test_an_epic_with_no_goal_sentence_may_gain_one():
    old = {"goal": "Move report delivery from PDF to the app. Buyers read it on the site and it is the base."}
    new = {"goal": "Buyers get the report in the app.\n\nMove report delivery from PDF to the app."}
    assert rw.length_cap("epic", old, new) == rw.reading_length(old["goal"]) + rw.reading_length(
        "Buyers get the report in the app.")
    fine_old = {"goal": "Buyers get the report in the app.\n\nMore text."}
    assert rw.length_cap("epic", fine_old, new) == rw.reading_length(fine_old["goal"])


def test_a_cut_off_details_line_is_a_shape_problem():
    new = {"goal": "G.", "description": "A. B.\n\nDetails:\n- Why: PDF quality is hard to keep consistent,", "done_when": "- x"}
    assert any("cut off" in x for x in rw.shape_problems("task", {**new, "description": "long " * 50}, new))


def test_the_second_read_also_lists_what_the_rewrite_drops():
    judge = FakeModel({"unsupported": [], "dropped": ["Starts with a brainstorm, spec and mockup."]},
                      {"unsupported": [], "dropped": []})
    model = FakeModel(GOOD, GOOD)
    p = rw.propose(task_row(), model, judge=judge)
    assert "Starts with a brainstorm" in model.calls[1][-1]["content"] and p["status"] == "change"
    assert "dropped" in rw.judge_messages("o", "n", "t")[0]["content"]


def test_what_the_rewrite_drops_is_shown_to_the_reviewer_not_a_hold():
    # keeping every statement and getting shorter pull against each other on long cards: a drop is asked
    # about once, then shown next to the proposal for the owner to judge
    verdict = {"unsupported": [], "dropped": ["Starts with a brainstorm."]}
    p = rw.propose(task_row(), FakeModel(*times(GOOD)), judge=FakeModel(*times(verdict)))
    assert p["status"] == "change" and p["dropped"] == ["Starts with a brainstorm."]
    assert "Left out (check it does not matter)" in rw.side_by_side({"proposals": [p]})


# --- round 4: whole phrases, a number with its word, the drafter, the copy style ---

def test_a_wiki_title_is_one_fact_kept_whole():
    old = ("Why: buyers read it on the site. Wiki: Acme In-app Feedback design (context), Style-buddy App research, "
           "ADR-20261011 modular HTML report. Builds on [[Loopboard - Design]].")
    f = rw.facts(old)
    assert {"Acme In-app Feedback design", "Style-buddy App research", "ADR-20261011 modular HTML report",
            "Loopboard - Design"} <= set(f["phrase"])
    # every word of the title still shows elsewhere, but the title itself is gone: missing
    new = ("Why: buyers read it on the site; it is the base for the style-buddy app.\n\nDetails:\n- Wiki: Acme In-app "
           "Feedback design; ADR-20261011 modular HTML report; [[Loopboard - Design]]")
    assert rw.check(old, new)["missing"] == ["Style-buddy App research"]


def test_capitalised_words_in_a_row_are_one_name():
    f = rw.facts("Numbers come from PostHog and Google Search Console. The Acme CEO agents build it. "
                 "Move Acme to the app. AcmeHub Studio ships it.")
    assert "Move Acme" not in f["phrase"] and "AcmeHub Studio" in f["phrase"]
    assert "Google Search Console" in f["phrase"] and "Acme CEO" in f["phrase"]
    assert rw.present("phrase", "Google Search Console", "see google search console")
    assert not rw.present("phrase", "Google Search Console", "Google sees the Search Console")


def test_a_number_with_its_word_is_one_fact():
    old = '"Foto profesional" 16% of answers. They have the highest repeat-buyer rate (16%). It took 3 days.'
    f = rw.facts(old)
    assert {"16 … profesional", "16 … rate", "3 … days"} <= set(f["pair"])
    # the same 16 for one of the two facts only: the other is missing
    new = "Foto profesional has 16% of answers and the highest repeat-buyer rate. It took 3 days."
    assert rw.check(old, new)["missing"] == ["16 … rate"]
    both = "Foto profesional has 16% of answers; its repeat-buyer rate, 16%, is the highest. It took 3 days."
    assert rw.check(old, both)["missing"] == []


def test_a_number_takes_no_word_across_a_comma():
    assert rw.facts("Quality is hard to keep consistent, 39 of 42 buyers read it.")["pair"] == ["42 … buyers"]


def test_new_phrases_and_pairs_are_not_counted_as_added():
    # only the old text's phrases and pairs must stay; the model's own wording is not a new fact
    assert rw.check("Acme ships 3 exports.", "Acme Exports Team: 3 exports ship.")["added"] == ["Team"]


def test_the_prompt_lets_a_number_repeat_when_it_is_two_facts():
    system = rw.prompt(task_row())[0]["content"]
    assert "two different facts" in system


def test_the_prompt_carries_the_copy_style_and_worked_examples():
    system = rw.prompt(task_row())[0]["content"]
    assert "one idea per sentence" in system.lower() and "EXAMPLE 1" in system
    assert "DEMO" in system  # the public demo examples; real ones come from a private file by path


def test_examples_come_from_a_file_by_path(tmp_path):
    path = tmp_path / "ex.json"
    path.write_text(json.dumps([{"kind": "task", "old": {"title": "Acme widget", "goal": "x"},
                                 "answer": {"goal": "Acme widgets ship."}}]))
    system = rw.prompt(task_row(), examples=rw.load_examples(path))[0]["content"]
    assert "Acme widgets ship." in system and "EXAMPLE 2" not in system


def test_the_drafter_and_the_second_read_must_differ():
    with pytest.raises(SystemExit):
        rw.main(["--sqlite", "x.db", "--keys", "DEMO-1", "--drafter", rw.DEFAULT_JUDGE_MODEL])


def test_a_claude_drafter_goes_through_the_claude_cli(monkeypatch):
    calls = []

    class R:
        returncode, stderr = 0, ""
        stdout = json.dumps({"result": '{"goal": "x"}', "usage": {"input_tokens": 5, "cache_read_input_tokens": 7,
                                                                  "output_tokens": 3}, "total_cost_usd": 0.01})

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return R()

    monkeypatch.setattr(rw.subprocess, "run", run)
    c = rw.drafter_client("claude-cli:haiku", base_url=None, api_key=None)
    text, usage = c([{"role": "system", "content": "S"}, {"role": "user", "content": "U"}])
    assert text == '{"goal": "x"}' and usage == {"prompt_tokens": 12, "completion_tokens": 3, "cost_usd": 0.01}
    cmd, kw = calls[0]
    assert cmd[:4] == ["claude", "-p", "--model", "haiku"] and "--tools" in cmd and kw["input"] == "U"


def test_a_range_pairs_its_end_with_the_word():
    assert rw.facts("The site allows ~95-100 page loads per run.")["pair"] == ["100 … page"]


def test_a_wiki_list_in_brackets_keeps_its_last_title_whole():
    f = rw.facts("Test a reassurance line (wiki: Acme Funnel, Upload-screen Drop - Research).")
    assert f["phrase"][:2] == ["Acme Funnel", "Upload-screen Drop - Research"]


def test_a_description_sent_as_a_list_is_read_as_sentences_not_its_python_text():
    reply = {**GOOD, "description": ["Exports fail silently today.", "This lists them on the dashboard."]}
    new = rw.compose("task", reply, rw.old_fields(task_row()))
    assert new["description"].startswith("Exports fail silently today. This lists them on the dashboard.")
    assert "['" not in new["description"]


def test_drafter_options_go_into_the_request_body(monkeypatch):
    # Gemma 4 on Workers AI timed out with its thinking on; the chat template switch turns it off
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    args = rw.argparse.Namespace(model="@cf/google/gemma-4-26b-a4b-it", base_url=None,
                                 drafter_options='{"chat_template_kwargs": {"enable_thinking": false}}')
    c = rw._client(args, **rw.drafter_extra(args))
    assert c.extra == {"chat_template_kwargs": {"enable_thinking": False}}
    assert rw.drafter_extra(rw.argparse.Namespace(drafter_options=None)) == {}


def test_one_number_for_two_facts_is_not_said_twice():
    # the prompt allows it (16% of answers, and a 16% repeat-buyer rate); the repeat check must agree
    text = ("They have the highest repeat-buyer rate (16%).\nDetails:\n- Survey: \"Foto profesional\" 16%; "
            "about 62% of revenue.")
    assert rw.repeated_facts(text) == []
    assert rw.repeated_facts("Rate (16%).\nDetails:\n- The repeat-buyer rate (16%).") == ["16"]


def test_a_drafter_option_set_to_null_leaves_that_field_out(monkeypatch):
    # Claude Sonnet 5.5 through the AI Gateway refuses `temperature` (HTTP 400): --drafter-options '{"temperature": null}'
    bodies = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode()

    def fake_urlopen(req, timeout):
        bodies.append(json.loads(req.data))
        return Resp()

    monkeypatch.setattr(rw.urllib.request, "urlopen", fake_urlopen)
    rw.ModelClient("https://ai.example.com/v1", "k", "m", extra={"temperature": None, "reasoning_effort": "low"})(
        [{"role": "user", "content": "x"}])
    rw.ModelClient("https://ai.example.com/v1", "k", "m")([{"role": "user", "content": "x"}])
    assert "temperature" not in bodies[0] and bodies[0]["reasoning_effort"] == "low"
    assert bodies[1]["temperature"] == 0.2


def test_judge_options_go_into_the_second_reads_request_body(monkeypatch):
    # a cheaper second read: the same model with its thinking switched off
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    args = rw.argparse.Namespace(model="m", judge_model="j", base_url=None,
                                 judge_options='{"chat_template_kwargs": {"thinking": false}}')
    c = rw._client(args, model=args.judge_model, max_tokens=rw.JUDGE_MAX_TOKENS, **rw.judge_extra(args))
    assert c.model == "j" and c.extra == {"chat_template_kwargs": {"thinking": False}}
    assert rw.judge_extra(rw.argparse.Namespace(judge_options=None)) == {}


def test_the_full_pass_estimate_prices_the_drafter_and_a_gateway_second_read():
    ns = rw.argparse.Namespace
    args = ns(model="@cf/deepseek-ai/deepseek-v4.1-flash-1214", drafter="google/gemini-3.1-flash-lite",
              price_in=None, price_out=None)
    assert rw.drafter_price(args) == (0.25, 1.5)
    assert rw.drafter_price(ns(model="meta/muse-ember-1.0", drafter=None, price_in=None, price_out=None)) == (0.1, 0.5)
    assert rw.drafter_price(ns(model="m", drafter="google/gemini-3.1-flash-lite", price_in=1.0, price_out=2.0)) == (1.0, 2.0)
    assert rw.PRICES["google/gemini-2.5-flash-lite"] == (0.1, 0.4)
