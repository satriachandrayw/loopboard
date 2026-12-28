"""How each source's runs go: the `run.report` message (docs/contract.md) and what the board says from it.

One row per source, no history and no events: a report replaces what the one before it said. Nothing here is on a timer:
`quiet` is worked out when the page is read, so the check itself can never go silent."""
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import kinds
from .model import parse_ts, whole
from .redact import redact

MINUTE = 60
# Quiet: no good run for this many expected runs, and never sooner than the floor.
QUIET_RUNS, QUIET_FLOOR = 3, 15 * MINUTE
EVERY_DEFAULT = 15  # minutes, for a source that has not said how often it runs
SKIPPED_MAX = 50
CLOCKS_DIFFER = 5 * MINUTE  # a run that says it started further ahead than this is not compared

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
    started_at: str | None = Field(default=None, max_length=40)

    @field_validator("started_at")
    @classmethod
    def _time(cls, v):
        if v is not None:
            parse_ts(v)
        return v

    @model_validator(mode="after")
    def _agrees(self):
        self.skipped_total = max(self.skipped_total, len(self.skipped))
        if self.outcome == "partly_good" and not self.skipped_total:
            raise ValueError("a partly_good run says what it skipped")
        return self


class MessageIn(_Open):
    _whole = model_validator(mode="before")(whole)

    contract: Literal[1]
    id: str = Field(min_length=1, max_length=64)
    type: Literal["run.report"]
    run: Run


_COLUMNS = ("source", "first_heard_at", "last_heard_at", "last_good_at", "outcome", "reason", "records", "skipped_total",
            "skipped", "every_minutes", "started_at", "via_gateway")
_INSERT = f"insert into source_runs({', '.join(_COLUMNS)}) values ({', '.join('?' * len(_COLUMNS))}) on conflict(source) do update set "
_ALWAYS = ("last_heard_at = excluded.last_heard_at, last_good_at = coalesce(excluded.last_good_at, last_good_at), "
           "every_minutes = coalesce(excluded.every_minutes, every_minutes), reason = excluded.reason, "
           "started_at = excluded.started_at, via_gateway = excluded.via_gateway, ")
# A run that started before the one last reported says nothing new. Without both times there is nothing to compare.
_NOT_OLDER = " where excluded.started_at is null or source_runs.started_at is null or excluded.started_at >= source_runs.started_at"
_REPLACE = _INSERT + _ALWAYS + ("outcome = excluded.outcome, records = coalesce(excluded.records, records), "
                                "skipped_total = excluded.skipped_total, skipped = excluded.skipped") + _NOT_OLDER
# Nothing changed at the source, so nothing was read or sent: what the last read skipped is still skipped.
_UNCHANGED = _INSERT + _ALWAYS + "outcome = case outcome when 'partly_good' then outcome else excluded.outcome end" + _NOT_OLDER


async def store(repo, *, source: str, run: Run, now: int, newest_with: tuple | None = None) -> None:
    """`newest_with`: the gateway's own statement, written in the same transaction (gateway.py)."""
    good = run.outcome in ("good", "partly_good")
    partly = run.outcome == "partly_good"
    skipped = [{"id": redact(s.id), "reason": redact(s.reason)} for s in run.skipped] if partly else []
    values = (source, now, now, now if good else None, run.outcome, redact(run.reason) if run.outcome == "failed" and run.reason else None,
              run.records, run.skipped_total if partly else 0, json.dumps(skipped) if skipped else None, run.every_minutes,
              _started(run, now), int(newest_with is not None))
    await repo.batch([(_UNCHANGED if run.unchanged and run.outcome == "good" else _REPLACE, values),
                      *([newest_with] if newest_with else [])])


async def last_good(repo, source: str) -> int | None:
    """When the source's last good run was, as its report said; None when there was none."""
    row = await repo.first("select last_good_at from source_runs where source = ?", (source,))
    return row["last_good_at"] if row else None


def _started(run: Run, now: int) -> int | None:
    """When the run started, or None when it did not say or its clock is wrong: that must not make later reports look old."""
    at = parse_ts(run.started_at) if run.started_at else None
    return at if at is not None and at <= now + CLOCKS_DIFFER else None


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


async def _switches(repo, rows: dict[str, dict], ask) -> None:
    """Whether each source that reports through the gateway is switched on there. Kept in its row, so that without an answer
    the board goes on with what it last knew. `ask()` gives {source: on}, or None."""
    through = {n: r for n, r in rows.items() if r["via_gateway"]}
    said = await ask() if through and ask is not None else None
    moved = [(int(said[n]), n) for n, r in through.items() if n in (said or {}) and bool(said[n]) != bool(r["gateway_on"])]
    for on, n in moved:
        rows[n]["gateway_on"] = on
    if moved:
        try:
            await repo.batch([("update source_runs set gateway_on = ? where source = ?", m) for m in moved])
        except Exception as e:  # noqa: BLE001 - this read still answers right, and the next one writes it
            print(json.dumps({"level": "warn", "at": "sources", "error": f"{type(e).__name__}: {e}"[:300]}))


async def pages_of(repo, records: dict[str, list[str]]) -> dict[tuple[str, str], str]:
    """{(source, record): its page} of the records the board has with a page. No read without records."""
    refs = [[s, i] for s, ids in records.items() for i in ids]
    if not refs:
        return {}
    return {(r["source"], r["external_id"]): r["url"] for r in await repo.query(
        "select i.source, i.external_id, i.url from json_each(?) j join items i on i.source = json_extract(j.value, '$[0]') "
        "and i.external_id = json_extract(j.value, '$[1]') where i.url is not null", (json.dumps(refs),))}


async def listing(repo, *, now: int, ask=None) -> list[dict]:
    """Every source with a key that may send records, and every one that ever reported, by name. One that never
    reported is `unknown`, never quiet. `route`: how it reports, `gateway` or `direct`. One that reports through the
    gateway is `off` while it is switched off there, and a record it skipped has its page (`url`) when the board knows it."""
    keys = {r["source"]: bool(r["live"]) for r in await repo.query(
        "select source, max(revoked_at is null) as live from api_tokens where source is not null "
        "and instr(',' || replace(scopes, ' ', '') || ',', ',ingest,') > 0 group by source")}
    rows = {r["source"]: r for r in await repo.query(f"select {', '.join(_COLUMNS)}, gateway_on from source_runs")}
    await _switches(repo, rows, ask)
    notes = {r["source"] for r in await repo.query("select distinct source from project_contexts c "
                                                    "where not exists (select 1 from items i where i.source = c.source)")}
    skipped = {n: json.loads(r["skipped"]) for n, r in rows.items() if r["skipped"]}
    pages = await pages_of(repo, {n: [s["id"] for s in ss] for n, ss in skipped.items() if rows[n]["via_gateway"]})
    out = []
    for name in sorted({*rows, *(n for n, live in keys.items() if live)}):
        r = rows.get(name)
        if r is None:
            out.append({"name": name, "state": "unknown", "route": "direct"})
            continue
        out.append({"name": name, "route": "gateway" if r["via_gateway"] else "direct",
                    "state": state(r, now=now, connected=bool(r["gateway_on"]) if r["via_gateway"] else keys.get(name, False)),
                    "last_heard_at": r["last_heard_at"], "last_good_at": r["last_good_at"],
                    "last_run": r["outcome"], "reason": r["reason"], "records": r["records"],
                    "skipped_total": r["skipped_total"],
                    "skipped": [{**s, **({"url": pages[name, s["id"]]} if (name, s["id"]) in pages else {})} for s in skipped.get(name, [])],
                    "every_minutes": r["every_minutes"],
                    **({"notes_only": True} if name in notes or (not r["via_gateway"] and kinds.source(name).kind == "context") else {})})
    return out
