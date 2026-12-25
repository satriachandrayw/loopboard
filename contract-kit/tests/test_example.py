"""The connector in example/ passes the whole kit. It was written by someone who had only the documents."""
import json
import sys
from pathlib import Path

from contract_kit import checks, connector_checks

EXAMPLE = Path(__file__).resolve().parents[1] / "example"


def test_the_example_passes():
    declaration = json.loads((EXAMPLE / "connector.json").read_text())
    benches = []

    def bench():
        benches.append(connector_checks.Bench(f"{sys.executable} {EXAMPLE / 'adapter.py'}", declaration))
        return benches[-1]
    try:
        results = checks.run(connector_checks.CHECKS, bench)
    finally:
        for b in benches:
            b.close()
    assert {r.name: r.why for r in results if r.outcome == "fail"} == {}
    assert {r.name for r in results if r.outcome == "skip"} == {"hold-is-over"}
