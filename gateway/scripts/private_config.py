"""The gateway's private deploy config: wrangler.jsonc plus the two things that are not public, its database id and its address.

    python3 scripts/private_config.py make --database-id <id> --address loopboard-gateway.<domain> > <file>
    python3 scripts/private_config.py check <file>      prints the address; refuses anything that is not this gateway

The check runs before every deploy. A wrong config, such as the board's own, would put the gateway's code over another Worker."""
import argparse
import json
import re
import sys
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "wrangler.jsonc"
ADDRESS = re.compile(r"loopboard-gateway(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?){2,3}")
ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def load(text: str) -> dict:
    """JSON with whole-line comments, the only kind these files have."""
    return json.loads("\n".join(line for line in text.splitlines() if not line.strip().startswith("//")))


def problem(got: dict) -> str | None:
    """What is wrong, without showing a value: this prints into a public log."""
    want = load(PUBLIC.read_text(encoding="utf-8"))
    if not isinstance(got, dict) or got.get("name") != want["name"]:
        return "its name is not the gateway's"
    db = got.get("d1_databases")
    if not isinstance(db, list) or len(db) != 1 or not ID.fullmatch(str(db[0].get("database_id"))) or not str(db[0]["database_id"]).strip("0-"):
        return "it has no database id"
    routes = got.get("routes")
    if not isinstance(routes, list) or len(routes) != 1 or routes[0].get("custom_domain") is not True or set(routes[0]) != {"pattern", "custom_domain"}:
        return "it needs exactly one address, as a custom domain"
    if not ADDRESS.fullmatch(str(routes[0]["pattern"])):
        return "its address is not loopboard-gateway.<domain>"
    want["d1_databases"][0]["database_id"], want["routes"] = db[0]["database_id"], routes
    differs = sorted(k for k in want.keys() | got.keys() if want.get(k) != got.get(k))
    return f"it differs from gateway/wrangler.jsonc in: {', '.join(differs)}" if differs else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_subparsers(dest="what", required=True)
    make = what.add_parser("make")
    make.add_argument("--database-id", required=True)
    make.add_argument("--address", required=True)
    what.add_parser("check").add_argument("file", type=Path)
    a = ap.parse_args()
    if a.what == "make":
        config = load(PUBLIC.read_text(encoding="utf-8"))
        config["d1_databases"][0]["database_id"] = a.database_id
        config["routes"] = [{"pattern": a.address, "custom_domain": True}]
    else:
        try:
            config = load(a.file.read_text(encoding="utf-8"))
        except ValueError:
            sys.exit("deploy config refused: it is not JSON")
    if wrong := problem(config):
        sys.exit(f"deploy config refused: {wrong}")
    print(json.dumps(config, indent=2) if a.what == "make" else config["routes"][0]["pattern"])


if __name__ == "__main__":
    main()
