"""The stand-in gateway passes every gateway check, and one that breaks a rule fails the check for that rule."""
import time

import pytest

from contract_kit import checks, gateway_checks
from contract_kit.standin import Gateway, serve

KEYS = {"key-main": "main", "key-second": "main", "key-other": "other"}

# A rule switched off in the stand-in -> the checks that must notice.
FAULTS = {
    "no_repeat_check": {"repeated-message", "repeated-listing", "same-id-twice-at-once"},
    "forgets_the_answer": {"repeated-message", "repeated-listing"},
    "last_wins": {"wrong-order", "gone", "gone-before-known", "old-removal"},
    "tie_keeps_first": {"same-version", "comes-back"},
    "all_or_nothing": {"bad-among-good"},
    "bad_reads_as_accepted": {"bad-among-good"},
    "refuses_unknown": {"unknown-field"},
    "forgets_gone": {"gone", "gone-before-known"},
    "asks_nothing": {"listing-asks"},
    "partial_closes": {"partial-listing-closes-nothing"},
    "closes_newer": {"out-of-date-listing", "clocks-differ"},
    "asks_newer": {"slow-listing"},
    "older_listing": {"out-of-date-listing"},
    "no_margin": {"clocks-differ"},
    "future_listing": {"clocks-differ"},
    "no_share_guard": {"too-much-would-close"},
    "closes_unread": {"unread-is-left-alone"},
    "unread_and_read": {"listing-names-an-id-twice"},
    "late_report_wins": {"late-report"},
    "future_report_counts": {"late-report"},
    "no_lease": {"command-taken-once"},
    "never_free": {"hold-ends"},
    "old_lease_counts": {"hold-ends"},
    "offers_unsure": {"unsure-and-no-way-to-look"},
    "unsure_expires": {"too-old"},
    "no_order": {"order-of-commands"},
    "shares_commands": {"connectors-are-apart"},
    "any_key": {"keys"},
}


def failures(faults=(), only=()):
    gateway = Gateway(KEYS, clock=time.time, faults=faults)
    server = serve(gateway)
    try:
        keys = {"main": "key-main", "second": "key-second", "other": "key-other"}
        results = checks.run(gateway_checks.CHECKS, lambda: gateway_checks.Kit(server.url, server.url + "/kit", keys), only)
    finally:
        server.close()
    assert results and not [r for r in results if r.outcome == "skip"]
    return {r.name: r.why for r in results if r.outcome == "fail"}


def test_a_gateway_that_follows_the_contract_passes():
    assert failures() == {}


@pytest.mark.parametrize("fault", FAULTS)
def test_a_broken_gateway_fails(fault):
    assert set(failures({fault}, FAULTS[fault])) == FAULTS[fault]


def test_every_fault_of_the_stand_in_is_covered():
    import inspect
    import re

    from contract_kit import standin
    assert set(re.findall(r'"([a-z_]+)" (?:not )?in self\.faults', inspect.getsource(standin))) == set(FAULTS)
