"""One source: who a key belongs to, and how every change to a source is made one after the other."""
import asyncio
import hashlib
import json
import random
from datetime import UTC, datetime

from .db import Moved

TRIES = 12  # times a change starts over because another one of the same source came first


class Refused(Exception):
    """The whole request gets this status, and nothing of it is stored."""

    def __init__(self, status: int, error: str, detail: str, retry_after: int | None = None):
        super().__init__(detail)
        self.status, self.body, self.retry_after = status, {"error": error, "detail": detail}, retry_after


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(text: str) -> int:
    """Milliseconds. schema.py has already refused what is no time."""
    return int(datetime.fromisoformat(text).timestamp() * 1000)


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


async def of_key(repo, auth: str | None) -> str:
    """The source a key belongs to. It is never read from the message."""
    scheme, _, key = (auth or "").partition(" ")
    if scheme.lower() != "bearer" or not key:
        raise Refused(401, "unknown_key", "send Authorization: Bearer <key>")
    [rows] = await repo.read(("select s.source, s.switched_on from keys k join sources s on s.source = k.source "
                              "where k.hash = ? and k.revoked_at is null", (key_hash(key.strip()),)))
    if not rows:
        raise Refused(401, "unknown_key", "this key is not known")
    if not rows[0]["switched_on"]:
        raise Refused(403, "switched_off", "this source is switched off")
    return rows[0]["source"]


async def change(repo, source: str, plan):
    """Make one change to a source. `plan()` reads, decides, and returns (result, rev, seq, statements). The statements are
    written only if nobody changed the source since `rev` was read; else it starts over. No statements: nothing is written."""
    for n in range(TRIES):
        result, rev, seq, stmts = await plan()
        if not stmts:
            return result
        try:
            await repo.write([("update sources set rev = ?, seq = ? where source = ?", (rev + 1, seq, source)), *stmts])
            return result
        except Moved:
            await asyncio.sleep(random.uniform(0, 0.02 * (n + 1)))
    raise Refused(503, "busy", "too many requests of this source at the same moment; send it again")
