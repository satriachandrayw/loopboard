"""What a run did, and its report to Loopboard (docs/contract.md, `run.report`).

A connector notes each record it cannot read in `Skips` and carries on, so one bad record never stops its source. After
the run the `Reporter` says how it went: good, partly good (with what was skipped and why), failed, or switched off. The
report is sent apart from the records and best effort: it never changes the run's own result or exit code. A report that
does not arrive shows on the board by itself, as a source with no good update.
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from collections.abc import Mapping

from .contract import IngestRejected, SourceError

CONTRACT = 1
PATH = "/api/ingest/messages"
EVERY_ENV = "LOOPBOARD_EVERY_MINUTES"
SKIPPED_MAX, ID_MAX, REASON_MAX = 50, 200, 200
ATTEMPTS = 2
FAILED_READS_MAX = 20


def clean(text, limit: int, secrets=()) -> str:
    """One line of at most `limit` characters, without the given secrets."""
    s = str(text)
    for secret in secrets:
        if secret:
            s = s.replace(secret, "***")
    s = " ".join(s.split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


class Skips:
    """The records a run left out: id -> the first reason given for it."""

    def __init__(self):
        self.reasons: dict[str, str] = {}
        self.refused: set[str] = set()  # the ones the server refused, so they were read but not stored
        self.failed_reads = 0

    def __len__(self) -> int:
        return len(self.reasons)

    def add(self, record_id, error) -> None:
        """`error` is a SourceError (its message is the reason), a plain text, or any other exception, which means
        the record does not have the shape the connector knows."""
        known = isinstance(error, (str, SourceError))
        self.reasons.setdefault(str(record_id), str(error) if known else "its data could not be read")

    def failed_read(self, record_id, error: Exception) -> None:
        """A request about this one record failed. After FAILED_READS_MAX of them the source itself is failing."""
        self.add(record_id, error)
        self.failed_reads += 1
        if self.failed_reads > FAILED_READS_MAX:
            raise error

    def refuse(self, record_id, error: IngestRejected) -> None:
        self.refused.add(str(record_id))
        self.add(record_id, f"refused by Loopboard: {error.detail or f'HTTP {error.status}'}")

    def require(self, read: int) -> None:
        """Every record unreadable is a source that failed, not a source with bad records."""
        if self.reasons and not read:
            raise SourceError(f"no record could be read: {next(iter(self.reasons.values()))}")


def every_minutes(env: Mapping[str, str]) -> int | None:
    """How often the run is scheduled, from the environment (the scheduler knows it, not the connector)."""
    v = (env.get(EVERY_ENV) or "").strip()
    return int(v) if v.isdigit() and 0 < int(v) <= 10080 else None


class Reporter:
    def __init__(self, env: Mapping[str, str], *, post, sleep=time.sleep):
        self.skips = Skips()
        self._every = every_minutes(env)
        self._post, self._sleep = post, sleep
        self._url = self._token = None
        self._secrets: list = []
        self.run: dict | None = None

    def connect(self, url: str, token: str | None, *secrets) -> None:
        """Where to report, once the config gave it. A dry run has no token, so it reports nothing."""
        if token:
            self._url, self._token = url.rstrip("/") + PATH, token
        self.hide(token, *secrets)

    def hide(self, *secrets) -> None:
        self._secrets += [s for s in secrets if s]

    def done(self, records: int) -> None:
        self.run = {"outcome": "partly_good" if self.skips else "good",
                    "records": max(records - len(self.skips.refused), 0)}

    def unchanged(self) -> None:
        self.run = {"outcome": "good", "unchanged": True}

    def failed(self, reason) -> None:
        self.run = {"outcome": "failed", "reason": clean(reason, REASON_MAX, self._secrets)}

    def off(self) -> None:
        self.run = {"outcome": "off"}

    def message(self) -> dict:
        run = dict(self.run or {})
        if run["outcome"] == "partly_good":
            run["skipped"] = [{"id": clean(i, ID_MAX, self._secrets), "reason": clean(r, REASON_MAX, self._secrets)}
                              for i, r in list(self.skips.reasons.items())[:SKIPPED_MAX]]
            run["skipped_total"] = len(self.skips)
        if self._every:
            run["every_minutes"] = self._every
        return {"contract": CONTRACT, "id": uuid.uuid4().hex, "type": "run.report", "run": run}

    def send(self) -> bool:
        """True when the report arrived. Any failure is one line on stderr."""
        if self.run is None or self._url is None or self._post is None:
            return False
        from .client import USER_AGENT
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json",
                   "User-Agent": USER_AGENT}
        body = json.dumps(self.message()).encode()  # one id for every attempt
        why = ""
        for attempt in range(1, ATTEMPTS + 1):
            try:
                self._post(self._url, body, headers)
                return True
            except IngestRejected as e:
                why = f"HTTP {e.status}" if e.status else "no connection"
                if 0 < e.status < 500:
                    break
            except Exception as e:  # noqa: BLE001 - a report never breaks the run it is about
                why = type(e).__name__
                break
            if attempt < ATTEMPTS:
                self._sleep(1)
        print(f"run report not sent ({why})", file=sys.stderr)
        return False
