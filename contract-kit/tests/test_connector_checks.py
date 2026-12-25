"""The toy connector passes every connector check, and one that breaks a rule fails the check for that rule."""
import re
import sys
from pathlib import Path

import pytest

from contract_kit import checks, connector_checks

TOY = Path(__file__).with_name("toy.py")
DECLARED = {"contract": 1, "name": "Toy", "every_minutes": 15, "commands": ["note"], "can_look_up": True}

# A rule the toy breaks -> the checks that must notice.
FAULTS = {
    "stops_at_bad": {"unreadable-record"},
    "hides_skipped": {"unreadable-record", "set-aside"},
    "bad_is_gone": {"unreadable-record"},
    "always_complete": {"unreadable-record"},
    "down_is_empty": {"source-down"},
    "failure_is_good": {"source-down"},
    "no_report": {"first-run"},
    "no_listing": {"first-run", "gateway-asks"},
    "no_agent": {"first-run"},
    "unknown_field": {"first-run"},
    "sends_all": {"nothing-changed", "one-change"},
    "same_fingerprint": {"one-change"},
    "time_in_fingerprint": {"nothing-changed"},
    "version_falls": {"one-change"},
    "id_from_content": {"gateway-down"},
    "large_requests": {"many-records"},
    "no_retry": {"lost-answer", "slow-down"},
    "new_ids_on_retry": {"lost-answer"},
    "forgets_failures": {"set-aside"},  # a change it could not send comes back through the next listing
    "hurries": {"slow-down"},
    "loops_on_set_aside": {"set-aside"},
    "ignores_listing_answer": {"listing-not-used"},
    "ignores_send": {"gateway-asks"},
    "ignores_held_version": {"gateway-asks"},
    "never_looks": {"lost-report"},
    "guesses_commands": {"unknown-command"},
    "acts_when_old": {"too-old"},
    "acts_when_done": {"record-is-finished"},
    "acts_before_unsure": {"lost-report"},
    "ignores_refusal": {"hold-is-over"},
}
CANNOT_LOOK = {"acts_before_unsure", "ignores_refusal"}


def results(monkeypatch, fault="", only=(), looks=True):
    monkeypatch.setenv("TOY_FAULT", fault)
    monkeypatch.setenv("TOY_LOOKS", "yes" if looks else "no")
    benches = []

    def bench():
        benches.append(connector_checks.Bench(f"{sys.executable} {TOY}", {**DECLARED, "can_look_up": looks}))
        return benches[-1]
    try:
        return {r.name: r for r in checks.run(connector_checks.CHECKS, bench, only)}
    finally:
        for b in benches:
            b.close()


@pytest.mark.parametrize("looks", (True, False))
def test_a_connector_that_follows_the_contract_passes(monkeypatch, looks):
    got = results(monkeypatch, looks=looks)
    assert {r.name: r.why for r in got.values() if r.outcome == "fail"} == {}
    assert {r.name for r in got.values() if r.outcome == "skip"} == ({"hold-is-over"} if looks else set())


@pytest.mark.parametrize("fault", FAULTS)
def test_a_broken_connector_fails(monkeypatch, fault):
    got = results(monkeypatch, fault, FAULTS[fault], looks=fault not in CANNOT_LOOK)
    assert {n for n, r in got.items() if r.outcome == "fail"} == FAULTS[fault]
    assert not [r.why for r in got.values() if r.why.startswith("unexpected")]


def test_every_fault_of_the_toy_is_covered():
    assert set(re.findall(r'FAULT [!=]= "([a-z_]+)"', TOY.read_text())) == set(FAULTS)


def test_a_connector_without_commands_skips_those_checks(monkeypatch):
    bench = connector_checks.Bench(f"{sys.executable} {TOY}", {**DECLARED, "commands": []})
    try:
        [r] = checks.run([connector_checks.command_once], lambda: bench)
    finally:
        bench.close()
    assert r.outcome == "skip"
