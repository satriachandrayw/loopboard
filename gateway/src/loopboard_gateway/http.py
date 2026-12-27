"""The address connectors use: from a request to a status and a JSON body."""
import json
import re

from . import commands, intake
from .source import Refused, of_key

MAX_BYTES = 1_000_000
REPORT = re.compile(r"/commands/([A-Za-z0-9_-]{1,64})/report")


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def parse(raw: bytes):
    if len(raw) > MAX_BYTES:
        raise Refused(413, "too_large", f"a request holds at most {MAX_BYTES:,} bytes")
    try:
        return json.loads(raw, parse_constant=_no_constant)
    except (ValueError, RecursionError):  # a UnicodeDecodeError is a ValueError
        raise Refused(422, "not_json", "the body is not JSON") from None


async def handle(repo, method: str, path: str, headers, read, *, now: int, slow_down=None) -> tuple[int, dict, dict, str | None]:
    """(status, body, headers, the source something waits for). `read()` gives the body, and is called only for a known key.
    `slow_down(source)` says whether the source has sent too many requests."""
    try:
        source = await of_key(repo, headers.get("authorization"))
        if slow_down is not None and await slow_down(source):
            raise Refused(429, "slow_down", "too many requests of this source; wait", retry_after=60)
        size = headers.get("content-length") or "0"
        if size.isdigit() and int(size) > MAX_BYTES:
            parse(b" " * (MAX_BYTES + 1))
        if (method, path) == ("POST", "/messages"):
            answer, waits = await intake.messages(repo, source, parse(await read()), now)
            return 200, answer, {}, source if waits else None
        if (method, path) == ("POST", "/commands/take"):
            return 200, await commands.take(repo, source, parse(await read()), now), {}, None
        if (method, path) == ("GET", "/commands/delivered"):
            return 200, await commands.delivered(repo, source, now), {}, None
        if method == "POST" and (m := REPORT.fullmatch(path)):
            return 200, await commands.report(repo, source, m.group(1), parse(await read()), now), {}, source
        raise Refused(404, "unknown_path", "no such path")
    except Refused as e:
        return e.status, e.body, {"Retry-After": str(e.retry_after)} if e.retry_after else {}, None
    except Exception as e:  # noqa: BLE001 - nothing was stored, and the connector sends it again
        print(json.dumps({"level": "error", "at": "request", "path": path[:100], "error": f"{type(e).__name__}: {e}"[:500]}))
        return 503, {"error": "not_stored", "detail": "the gateway has a problem and stored nothing; send it again"}, {}, None
