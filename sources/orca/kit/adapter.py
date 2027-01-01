"""Adapter for the contract kit (contract-kit/README.md): a made-up Orca with two bots in KIT_DIR, and one run of the connector on it.

`finish` cancels the item. An item that is done still takes a message, for its bot opens it again (../README.md); tests/test_commands.py
checks that."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import fake_orca

KIT = Path(os.environ["KIT_DIR"])
CONNECTOR = Path(__file__).resolve().parents[1] / "connector"
BOTS = ("Helper", "Second")


def step(name: str, arg: str = "") -> dict | None:
    w = fake_orca.World(KIT / "orca")
    if name == "reset":
        w = fake_orca.make(KIT / "orca")
        for b in BOTS:
            w.bot(b.lower(), b)

        def fill(x):
            x["items"], x["events"] = {}, {}
        w.change(fill)
        ids = [str(n) for n in range(1, int(arg) + 1)]
        for n in ids:
            w.item(int(n), BOTS[int(n) % 2], status="planned")
        return {"open": ids}
    if name == "add":
        n = max(map(int, w.read()["items"])) + 1
        w.item(n, BOTS[n % 2], status="planned")
        return {"id": str(n)}
    if name == "change":
        w.item(int(arg), title=f"Item {arg}, changed at {time.time_ns()}")
    elif name == "finish":
        w.item(int(arg), status="canceled", closedAt=int(time.time() * 1000))
    elif name == "remove":
        w.change(lambda x: (x["items"].pop(arg), x["events"].pop(arg)))
    elif name == "break":  # what an item of another version looks like: no status
        w.item(int(arg), status=None)
    elif name == "mend":
        w.item(int(arg), status="planned")
    elif name in ("down", "up"):
        w.faults(down=name == "down")
    elif name == "delivered":
        return {"times": w.times(arg)}
    elif name == "run":
        config = KIT / "orca.toml"
        config.write_text(f'[general]\nhuman = "owner"\n[orca]\ncli = {json.dumps(str(w.program))}\nbots_dir = {json.dumps(str(w.bots))}\nmemory = "memory.json"\n')
        subprocess.run([sys.executable, "-I", str(CONNECTOR), "--config", str(config)], timeout=170, stdout=sys.stderr)
    else:
        raise SystemExit(f"unknown step {name}")
    return None


if __name__ == "__main__":
    if said := step(*sys.argv[1:]):
        print(json.dumps(said))
