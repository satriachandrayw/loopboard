"""How each source's runs go: the `run.report` message (docs/contract.md) and what the board says from it.

One row per source, no history and no events: a report replaces what the one before it said. Nothing here is on a timer:
`quiet` is worked out when the page is read, so the check itself can never go silent."""
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .redact import redact

MINUTE = 60
# Quiet: no good run for this many expected runs, and never sooner than the floor.
QUIET_RUNS, QUIET_FLOOR = 3, 15 * MINUTE
EVERY_DEFAULT = 15  # minutes, for a source that has not said how often it runs
SKIPPED_MAX = 50

Text = Annotated[str, Field(min_length=1, max_length=200)]


class _Open(BaseModel):
    """A part of the contract: a field this version does not know is ignored, never a reason to refuse."""
    model_config = ConfigDict(extra="ignore")


class Skipped(_Open):
    id: Text
    reason: Text


class Run(_Open):
    outcome: Literal["good", "partly_good", "failed", "off"]
    records: int | None = Field(default=None, ge=0, le=10_000_000)
    unchanged: bool = False
    skipped: list[Skipped] = Field(default_factory=list, max_length=SKIPPED_MAX)
    skipped_total: int = Field(default=0, ge=0, le=10_000_000)
    reason: Text | None = None
    every_minutes: int | None = Field(default=None, ge=1, le=10080)

    @model_validator(mode="after")
    def _agrees(self):
        self.skipped_total = max(self.skipped_total, len(self.skipped))
        if self.outcome == "partly_good" and not self.skipped_total:
            raise ValueError("a partly_good run says what it skipped")
        return self


class MessageIn(_Open):
    contract: Literal[1]
    id: str = Field(min_length=1, max_length=64)
    type: Literal["run.report"]
    run: Run


_COLUMNS = ("source", "first_heard_at", "last_heard_at", "last_good_at", "outcome", "reason", "records", "skipped_total",
            "skipped", "every_minutes")
_INSERT = f"insert into source_runs({', '.join(_COLUMNS)}) values ({', '.join('?' * len(_COLUMNS))}) on conflict(source) do update set "
_ALWAYS = ("last_heard_at = excluded.last_heard_at, last_good_at = coalesce(excluded.last_good_at, last_good_at), "
           "every_minutes = coalesce(excluded.every_minutes, every_minutes), reason = excluded.reason, ")
_REPLACE = _INSERT + _ALWAYS + ("outcome = excluded.outcome, records = coalesce(excluded.records, records), "
                                "skipped_total = excluded.skipped_total, skipped = excluded.skipped")
# Nothing changed at the source, so nothing was read or sent: what the last read skipped is still skipped.
_UNCHANGED = _INSERT + _ALWAYS + "outcome = case outcome when 'partly_good' then outcome else excluded.outcome end"


async def store(repo, *, source: str, run: Run, now: int) -> None:
    good = run.outcome in ("good", "partly_good")
    partly = run.outcome == "partly_good"
    skipped = [{"id": redact(s.id), "reason": redact(s.reason)} for s in run.skipped] if partly else []
    values = (source, now, now, now if good else None, run.outcome, redact(run.reason) if run.outcome == "failed" and run.reason else None,
              run.records, run.skipped_total if partly else 0, json.dumps(skipped) if skipped else None, run.every_minutes)
    await repo.batch([(_UNCHANGED if run.unchanged and run.outcome == "good" else _REPLACE, values)])


def quiet_after(every_minutes: int | None) -> int:
    """Seconds without a good run after which a source is quiet."""
    return max(QUIET_RUNS * (every_minutes or EVERY_DEFAULT) * MINUTE, QUIET_FLOOR)


def state(row: dict, *, now: int, connected: bool = True) -> str:
    """`off`, `quiet`, `partly_good` or `good`. A source whose key was revoked is switched off too."""
    if row["outcome"] == "off" or not connected:
        return "off"
    since = row["last_good_at"] if row["last_good_at"] is not None else row["first_heard_at"]
    if now - since >= quiet_after(row["every_minutes"]):
        return "quiet"
    return "partly_good" if row["outcome"] == "partly_good" else "good"


async def listing(repo, *, now: int) -> list[dict]:
    """Every source with a key that may send records, and every one that ever reported, by name. One that never
    reported is `unknown`, never quiet."""
    keys = {r["source"]: bool(r["live"]) for r in await repo.query(
        "select source, max(revoked_at is null) as live from api_tokens where source is not null "
        "and instr(',' || replace(scopes, ' ', '') || ',', ',ingest,') > 0 group by source")}
    rows = {r["source"]: r for r in await repo.query(f"select {', '.join(_COLUMNS)} from source_runs")}
    out = []
    for name in sorted({*rows, *(n for n, live in keys.items() if live)}):
        r = rows.get(name)
        if r is None:
            out.append({"name": name, "state": "unknown"})
            continue
        out.append({"name": name, "state": state(r, now=now, connected=keys.get(name, False)),
                    "last_heard_at": r["last_heard_at"], "last_good_at": r["last_good_at"],
                    "last_run": r["outcome"], "reason": r["reason"], "records": r["records"],
                    "skipped_total": r["skipped_total"], "skipped": json.loads(r["skipped"]) if r["skipped"] else [],
                    "every_minutes": r["every_minutes"]})
    return out
