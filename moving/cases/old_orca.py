"""One run of the old script for one bot, sent to another address than its config says: python3 old_orca.py <config> <address>.

The config keeps the board's real address, for that is how the script knows the page of a task."""
import sys
from pathlib import Path

from loopboard_connectors import cli, client, runs

config, address = Path(sys.argv[1]), sys.argv[2]
real = client._urllib_post


def post(url: str, body: bytes, headers: dict) -> dict:
    return real(address.rstrip("/") + url[url.index("/api/"):], body, headers)


assert runs.PATH.startswith("/api/")
sys.exit(cli.main(["sync", "orca", "--config", str(config)], post=post, report_post=post))
