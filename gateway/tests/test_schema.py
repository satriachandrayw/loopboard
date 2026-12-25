"""schema.py reads the contract the same way as the jsonschema package that the kit uses."""
import copy
import json
import random

from contract_kit import schema as kit

from loopboard_gateway import schema
from tests.world import World

ODD = [None, True, 0, -1, 1.0, 1.5, 2**60, "", " ", "x" * 5000, "human:me", "2026-02-01T00:00:00Z",
       "nonsense", [], [1], ["a", "a"], {}, {"id": "x"}, "good", "failed", "done", "question", "context", "run.report", "listing"]


def samples():
    w = World()
    at = "2026-02-01T10:00:00+07:00"
    full = w.record(kind="change", source_state="s", labels=["a"], owner="agent:x", waits_on="human:me", project="P", epic="P-E1", task="P-1",
                    refs=["A-1"], own_task=True, text="t", done_when=["x"], url="https://example.com", last_activity_at=at, not_read=["owner"],
                    addresses=["https://example.com/1"], progress=[{"id": "1", "at": at, "by": "x", "kind": "comment", "text": "t"}],
                    sign_of_life={"at": at, "note": "n", "idle": False}, wait={"until": at}, change={"branch": "b", "merged_at": at})
    return [full, w.record(kind="question", question={"text": "Why?", "status": "open"}), w.record(kind="context"), w.gone(), w.listing({"a": "1"}, unread=["b"]),
            w.report(started_at=at, every_minutes=5), w.report(outcome="failed", reason="x"),
            w.report(outcome="partly_good", skipped_total=1, skipped=[{"id": "1", "reason": "x"}])]


def places(v, at=()):
    yield at
    for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
        yield from places(x, (*at, k))


def changed(m, rng):
    m = copy.deepcopy(m)
    path = rng.choice([p for p in places(m) if p])
    node = m
    for k in path[:-1]:
        node = node[k]
    what = rng.random()
    if what < 0.3 and isinstance(node, dict):
        del node[path[-1]]
    elif what < 0.45 and isinstance(node, dict):
        node["extra"] = rng.choice(ODD)
    else:
        node[path[-1]] = copy.deepcopy(rng.choice(ODD))
    return m


def test_same_verdict_as_the_jsonschema_package():
    rng, verdicts = random.Random(7), {True: 0, False: 0}
    for m in samples() * 500:
        for _ in range(rng.randint(0, 2)):
            m = changed(m, rng)
        fine = not kit.problems("message", m)
        assert (schema.problem("message", m) is None) == fine, (json.dumps(m)[:600], schema.problem("message", m), kit.problems("message", m)[:1])
        verdicts[fine] += 1
        if fine:
            assert sorted(schema.unknown("message", m)) == sorted(kit.unknown("message", m)), json.dumps(m)[:600]
    assert min(verdicts.values()) > 500, verdicts


def test_a_line_break_at_the_end_is_not_part_of_the_form():
    """The jsonschema package lets it through, because in Python `$` also matches before a last line break."""
    assert schema.problem("message", World().report(started_at="2026-02-01T00:00:00Z\\n"))


def test_a_time_on_no_calendar_is_refused():
    w = World()
    assert "no real time" in schema.problem("message", w.record(last_activity_at="2026-02-31T10:00:00Z"))
    assert "no real time" in schema.problem("message", w.report(started_at="2026-02-31T10:00:00Z"))
