"""docs/contract-fields.md names every field the connectors send or read today, and nothing else."""
import re
from pathlib import Path

import pytest

from loopboard import model, runner_queue, source_runs
from loopboard.card_answers import answer_stmts
from loopboard.routes import runners

DOC = (Path(__file__).resolve().parents[2] / "docs" / "contract-fields.md").read_text()

MODELS = {
    ("A request", 0): model.IngestIn, ("An item", 0): model.ItemIn,
    ("A decision on an item", 0): model.DecisionIn, ("A decision on an item", 1): model.AskedInIn,
    ("Small parts of an item", 0): model.AskedCodeIn, ("Small parts of an item", 1): model.ItemAnswerIn,
    ("Small parts of an item", 2): model.ProgressIn, ("Small parts of an item", 3): model.WaitIn,
    ("A question card", 0): model.CardIn, ("A question card", 1): model.CardButtonIn, ("A question card", 2): model.CardFormIn,
    ("A question card", 3): model.CardOptionIn, ("A question card", 4): model.CardQuestionIn, ("A question card", 5): model.SettledCardIn,
    ("A project's context", 0): model.ProjectContextIn, ("A project's context", 1): model.TopicIn,
    ("The list of switches", 0): model.SwitchesIn, ("The list of switches", 1): model.SwitchReportIn, ("The list of switches", 2): model.SwitchIn,
    ("The list of switches", 3): model.SwitchTestIn, ("The list of switches", 4): model.BrokenSwitchIn,
    ("The run report", 0): source_runs.Run, ("Saying what became of it", 0): runners.AckIn,
}


def rows(heading: str, n: int) -> list[str]:
    """The first column of the n-th table under a heading."""
    part = re.split(r"^## ", DOC.split(f"\n## {heading}\n", 1)[1], maxsplit=1, flags=re.M)[0]
    tables = [t for t in re.split(r"\n\s*\n", part) if t.lstrip().startswith("|")]
    return re.findall(r"^\| `([a-z_]+)` \|", tables[n], re.M)


@pytest.mark.parametrize("where", MODELS, ids=lambda w: f"{w[0]} {w[1]}")
def test_every_field_that_is_sent_has_a_row(where):
    assert sorted(rows(*where)) == sorted(MODELS[where].model_fields)


def test_every_field_of_a_queued_message_has_a_row():
    row = dict.fromkeys((*runner_queue.VIEW_KEYS, "task_done_when", "task_project", "task_goal", "task_text", "task_id", "held_reason", "held_at",
                         "not_sent_reason", "not_sent_at", "link", "source_ref", "reply_by", "decision_code"))
    row |= {"runner": runner_queue.QUEUES[-1], "target": "task:DEMO-1", "task_key": "DEMO-1", "card_answer": '{"id": "1"}', "created_at": 1,
            "about_kind": "answer", "about_question": "q", "about_text": "t"}
    assert sorted(rows("A message in the queue", 0)) == sorted([*runner_queue.view(row), "on_board"])


def test_every_field_of_a_card_answer_has_a_row():
    import json
    from types import SimpleNamespace
    card = {"id": "c", "kind": "k", "url": None, "buttons": [{"id": "accept", "label": "Yes"}, {"id": "reject", "label": "No"}],
            "form": {"type": "confirm", "version": "0" * 16}}
    body = SimpleNamespace(action="accept", options=[], reason=None, answers=[], expected_seq=1)
    row = {"card": json.dumps(card), "id": 1, "task_id": 1, "target": "t", "not_sent": None}
    queued = next(args for sql, args in answer_stmts(row, body, who="human:owner", actor="a", now=1) if "card_answer" in sql)
    press = next(json.loads(a) for a in queued if isinstance(a, str) and a.startswith("{"))
    assert sorted(rows("A message in the queue", 1)) == sorted(press)


def test_every_reason_has_a_row():
    rq = runner_queue
    there = {r for r in rq.HELD + rq.HELD_ANSWER + rq.NOT_SENT + rq.NOT_SENT_ANSWER if not r.endswith("_down")}
    assert sorted(rows("Saying what became of it", 1)) == sorted(there)
    assert "| `…_down`, with the source's name | `source_down` |" in DOC
