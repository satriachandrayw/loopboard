"""The command line, as someone with another language uses it: only addresses, keys and an adapter."""
import json
import sys
import time
from pathlib import Path

from contract_kit import cli
from contract_kit.standin import Gateway, serve

TOY = f"{sys.executable} {Path(__file__).with_name('toy.py')}"


def test_the_gateway_command(capsys):
    server = serve(Gateway({"a": "main", "b": "other"}, clock=time.time, faults={"last_wins"}))
    base = ["gateway", "--address", server.url, "--test-address", server.url + "/kit", "--key", "a", "--other-key", "b", "--only"]
    try:
        assert cli.main([*base, "one-report-alone", "two-keys"]) == 0
        assert cli.main([*base, "wrong-order"]) == 1
        assert cli.main([*base, "no-such-check"]) == 1
    finally:
        server.close()
    out = capsys.readouterr().out
    assert "ok    one-report-alone" in out and "skip  two-keys: no --second-key was given" in out
    assert "FAIL  wrong-order" in out and "FAILED: 0 ok, 1 failed, 0 do not apply" in out


def test_the_connector_command(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("TOY_FAULT", raising=False)
    said = {"contract": 1, "name": "Toy", "every_minutes": 15, "commands": ["note"], "can_look_up": True}
    file = tmp_path / "connector.json"
    file.write_text(json.dumps(said))
    base = ["connector", "--adapter", TOY, "--declaration", str(file), "--only", "first-run"]
    assert cli.main(base) == 0
    monkeypatch.setenv("TOY_FAULT", "no_report")
    assert cli.main(base) == 1
    file.write_text(json.dumps({**said, "every_minutes": 0}))
    assert cli.main(base) == 2
    assert "the declaration is not in the format: every_minutes" in capsys.readouterr().err
