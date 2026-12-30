"""Create an API token. Prints the token once and the INSERT with only its hash."""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from loopboard.auth import new_token  # noqa: E402
from loopboard.plugins import PLUGINS, scope as plugin_scope  # noqa: E402
from loopboard.runner_queue import QUEUES, scope  # noqa: E402

RUNNER_SCOPES = tuple(scope(r) for r in QUEUES)
PLUGIN_SCOPES = tuple(plugin_scope(p) for p in PLUGINS)


def q(s):
    return "NULL" if s is None else "'" + s.replace("'", "''") + "'"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--scopes", required=True)
    ap.add_argument("--source")
    a = ap.parse_args()
    scopes = [x.strip() for x in a.scopes.split(",")]
    if not scopes or not set(scopes) <= {"ingest", "read", "write", "docs", "human", "decision:ack", "answer:relay",
                                           *RUNNER_SCOPES, *PLUGIN_SCOPES}:
        ap.error("scopes must be a comma list of ingest, read, write, docs, human, decision:ack, answer:relay, "
                 + ", ".join((*RUNNER_SCOPES, *PLUGIN_SCOPES)))
    if "answer:relay" in scopes and scopes != ["answer:relay"]:
        ap.error("answer:relay is a narrow relay token: it goes alone, with no other scope")
    for runner in RUNNER_SCOPES:
        if runner in scopes and scopes != [runner]:
            ap.error(f"{runner} is one runner's queue token: it goes alone, with no other scope")
    for plugin in PLUGIN_SCOPES:
        if plugin in scopes and scopes != [plugin]:
            ap.error(f"{plugin} is one plugin's key: it goes alone, with no other scope")
    if "human" in scopes and ("ingest" in scopes or not {"read", "write"} & set(scopes)):
        ap.error("human goes with read and/or write, never with ingest")
    if "ingest" in scopes and not a.source:
        ap.error("ingest tokens must be bound to one source (--source)")
    if a.source and set(scopes) != {"ingest"}:
        ap.error("--source is only valid for ingest-only tokens (no read or write)")
    a.scopes = ",".join(scopes)
    token, h = new_token()
    print(f"TOKEN={token}")
    print(
        "INSERT INTO api_tokens(name, token_hash, scopes, source, created_at) VALUES "
        f"({q(a.name)}, {q(h)}, {q(a.scopes)}, {q(a.source)}, {int(time.time())});"
    )


if __name__ == "__main__":
    main()
