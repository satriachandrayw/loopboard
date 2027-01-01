"""One run of the Orca connector: python3 <this folder> --config connectors-orca.toml

    --warm   read everything, send nothing, and remember how far. Before the switch, so that the first real run is short: what was
             written until then is on the board already, from the old script.

The gateway's address and this connector's key come from the environment (talk.py). Exit 0: the run was good or partly good.
1: it failed, and the report says why. 2: the settings are wrong. 75: another run is still going."""
import argparse
import fcntl
import json
import os
import re
import sys
import time
from pathlib import Path

import commands
import talk
from cli import Orca
from items import LISTED_MAX, Reader
from memory import Memory
from settings import WrongSettings
from settings import read as settings

EVERY_MINUTES = 5
PATIENCE = 150  # seconds to wait for a run that is still going


def version() -> str:
    """What the installer wrote beside this file."""
    try:
        return re.sub(r"[^A-Za-z0-9._-]", "", (Path(__file__).parent / "version").read_text())[:40] or "dev"
    except OSError:
        return "dev"


def alone(config: Path):
    """An open file that only one run can hold at a time."""
    f = config.open()
    for _ in range(PATIENCE * 2):
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            time.sleep(0.5)
    f.close()
    return None


def sync(gateway: talk.Gateway, orca: Orca, s: dict, memory: Memory, started: float) -> tuple[dict, object]:
    """Read every bot, say what is open, send what the gateway asks for. Returns the run's outcome and what was read."""
    found = Reader(orca, s, memory, now=int(started)).read()
    version_ = int(started * 1000)
    records = [talk.stamped(r, version_) for r in found.records]
    if found.unread and not records:
        raise talk.SourceFailed(f"no item could be read: {next(iter(found.unread.values()))}")
    named = records[:LISTED_MAX]
    unread = (found.unread.keys() | found.quiet) - {r["id"] for r in named}
    asked = gateway.listing(started, named, unread, found.complete and len(named) == len(records))
    sending = []
    for r in records:
        if r["id"] in asked:
            v = max(version_, asked[r["id"]])
            sending += [talk.stamped(old, v) for old in found.earlier.get(r["id"], ())] + [{**r, "version": v}]
    aside = gateway.changed(sending)
    _remember(memory, found, asked, aside)
    left_out = {found.shown.get(i, i): why for i, why in aside.items()}
    return talk.outcome(len(records) - len(aside), {**found.skipped, **left_out}), found


def _remember(memory: Memory, found, asked, aside) -> None:
    """How far each item was read, once the gateway has its lines. One it did not take is read again from where it was."""
    for n in found.fresh:
        if n in aside or n not in asked and n in found.earlier:
            if n in memory.items:
                found.states[n] = memory.items[n]
            else:
                found.states.pop(n, None)
    memory.items, memory.life, memory.records, memory.names = found.states, found.life, found.by_bot, found.names
    memory.save()


def main(argv=None, env=os.environ) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--warm", action="store_true")
    a = ap.parse_args(argv)
    config, started = a.config.expanduser(), time.time()
    address, key = env.get("LOOPBOARD_ADDRESS", ""), env.get("LOOPBOARD_KEY", "")
    try:
        if not a.warm and (not re.match(r"https://|http://(localhost|127\.0\.0\.1)(:|/|$)", address) or not key):
            raise WrongSettings("LOOPBOARD_ADDRESS must be an https address, and LOOPBOARD_KEY the key")
        s = settings(config)
    except WrongSettings as e:
        print(json.dumps({"connector": "orca", "error": str(e)}))
        return 2
    only_one = alone(config)
    if only_one is None:
        print(json.dumps({"connector": "orca", "error": "another run is still going"}))
        return 75
    with only_one:
        orca, memory = Orca(s["cli"], s["say"]), Memory(s["memory"])
        if a.warm:
            return warm(orca, s, memory)
        gateway, found = talk.Gateway(address, key, f"loopboard-orca/{version()}"), None
        started = time.time()
        try:
            run, found = sync(gateway, orca, s, memory, started)
        except (talk.SourceFailed, talk.GatewayFailed) as e:
            run = {"outcome": "failed", "reason": talk.one_line(e, talk.REASON_MAX)}
        except Exception as e:  # noqa: BLE001 - whatever stops a run, the board hears that it failed
            run = {"outcome": "failed", "reason": f"the connector stopped with an error ({type(e).__name__})"}
        if found is not None:
            try:
                desk = commands.Desk(orca, gateway, found, human=s["human"])
                desk.carry_out_all()
                memory.replies = desk.collect_replies(memory.replies)
                memory.save()
            except Exception as e:  # noqa: BLE001 - the records are there; a command that was not reported is looked up by the next run
                print(f"the commands stopped with an error: {type(e).__name__}: {e}", file=sys.stderr)
        said = talk.report(gateway, run, every_minutes=EVERY_MINUTES, started=started)
    print(json.dumps({"connector": "orca", **said}, ensure_ascii=False))
    return said["outcome"] == "failed"


def warm(orca: Orca, s: dict, memory: Memory) -> int:
    memory.before = None
    try:
        found = Reader(orca, s, memory, now=int(time.time())).read()
    except talk.SourceFailed as e:
        print(json.dumps({"connector": "orca", "error": str(e)}))
        return 1
    memory.items, memory.life, memory.records, memory.names, memory.replies = found.states, found.life, found.by_bot, found.names, {}
    memory.save()
    print(json.dumps({"connector": "orca", "read": len(found.records), "histories": len(found.fresh), "skipped": found.skipped}, ensure_ascii=False))
    return 0 if not found.skipped else 1


if __name__ == "__main__":
    sys.exit(main())
