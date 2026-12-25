"""Add a source to the gateway, or a second key to one. Prints the key once, and the SQL with only its fingerprint.

    uv run python scripts/make_source.py --source my-tracker --declaration connector.json
    uv run python scripts/make_source.py --source my-tracker --new-key
    uv run python scripts/make_source.py --source my-tracker --off      (or --on)
"""
import argparse
import base64
import json
import re
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from loopboard_gateway import schema  # noqa: E402
from loopboard_gateway.source import key_hash  # noqa: E402


def q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--declaration", type=Path)
    what.add_argument("--new-key", action="store_true")
    what.add_argument("--off", action="store_true")
    what.add_argument("--on", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", a.source):
        ap.error("a source is 2 to 32 of a-z, 0-9, _ and -, and starts with a letter")
    if a.off or a.on:
        print(f"UPDATE sources SET switched_on = {int(a.on)} WHERE source = {q(a.source)};")
        return
    now = int(time.time() * 1000)
    if a.declaration:
        said = json.loads(a.declaration.read_text(encoding="utf-8"))
        if wrong := schema.problem("declaration", said):
            ap.error(f"the declaration is not in the format: {wrong}")
        print("INSERT INTO sources(source, label, every_minutes, commands, can_look_up, created_at) VALUES "
              f"({q(a.source)}, {q(said['name'])}, {said['every_minutes']}, {q(json.dumps(said['commands']))}, "
              f"{int(said.get('can_look_up', False))}, {now});")
    key = "lbg_" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")
    print(f"INSERT INTO keys(hash, source, name, created_at) VALUES ({q(key_hash(key))}, {q(a.source)}, "
          f"{q(a.source + ' ' + time.strftime('%Y-%m-%d'))}, {now});")
    print(f"KEY={key}", file=sys.stderr)


if __name__ == "__main__":
    main()
