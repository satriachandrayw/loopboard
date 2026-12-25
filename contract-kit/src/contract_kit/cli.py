"""The command line of the kit; contract-kit/README.md says how to use it."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import checks, connector_checks, gateway_checks, schema
from .standin import Gateway, serve


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="contract-kit", description="Says whether a connector or a gateway follows docs/contract.md.")
    sub = p.add_subparsers(dest="what", required=True)
    c = sub.add_parser("connector", help="check a connector")
    c.add_argument("--adapter", required=True, help="the command that drives the connector and its test source")
    c.add_argument("--declaration", required=True, type=Path, help="JSON file: name, every_minutes, commands, can_look_up")
    g = sub.add_parser("gateway", help="check a gateway")
    g.add_argument("--address", required=True)
    g.add_argument("--test-address", required=True, help="where the gateway takes the three test requests")
    g.add_argument("--key", required=True, help="key of the connector `main`")
    g.add_argument("--second-key", help="another key of the same connector")
    g.add_argument("--other-key", required=True, help="key of the connector `other`")
    for x in (c, g):
        x.add_argument("--only", nargs="*", default=(), metavar="CHECK", help="run only these checks")
    s = sub.add_parser("standin", help="start the stand-in gateway, to try a connector by hand")
    s.add_argument("--port", type=int, default=8900)
    return p


def show(results: list[checks.Result]) -> int:
    words = {"pass": "ok  ", "fail": "FAIL", "skip": "skip"}
    for r in results:
        print(f"{words[r.outcome]}  {r.name}: {r.rule if r.outcome == 'pass' else r.why}")
        if r.outcome == "fail":
            print(f"      rule: {r.rule}")
    n = {o: sum(r.outcome == o for r in results) for o in words}
    print(f"\n{'FAILED' if n['fail'] else 'PASSED'}: {n['pass']} ok, {n['fail']} failed, {n['skip']} do not apply")
    return 1 if n["fail"] or not n["pass"] else 0


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    if args.what == "standin":
        gateway = Gateway({"kit-key": "main", "kit-key-2": "main", "kit-other-key": "other"}, clock=time.time)
        server = serve(gateway, args.port)
        print(f"address {server.url}, test address {server.url}/kit, keys kit-key, kit-key-2 and kit-other-key. Stop with Ctrl-C.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0
    if args.what == "gateway":
        keys = {"main": args.key, "second": args.second_key, "other": args.other_key}
        return show(checks.run(gateway_checks.CHECKS, lambda: gateway_checks.Kit(args.address, args.test_address, keys), args.only))
    declaration = json.loads(args.declaration.read_text(encoding="utf-8"))
    if wrong := schema.problems("declaration", declaration):
        print(f"the declaration is not in the format: {wrong[0]}", file=sys.stderr)
        return 2
    benches: list = []

    def bench():
        while benches:
            benches.pop().close()
        benches.append(connector_checks.Bench(args.adapter, declaration))
        return benches[-1]
    try:
        return show(checks.run(connector_checks.CHECKS, bench, args.only))
    finally:
        while benches:
            benches.pop().close()


if __name__ == "__main__":
    sys.exit(main())
