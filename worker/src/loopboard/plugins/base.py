"""What a plugin is (docs/plugins.md): one report that a script sends and one page that shows it. It only shows. All it may
ask of the board is which task a record belongs to."""
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from ..model import parse_ts, whole

MAX_BYTES = 64 * 1024  # of a report as it is sent; the table refuses more as well
CLOCKS_DIFFER = 5 * 60  # a report from further ahead has a wrong clock, and would make every later one look old


class Part(BaseModel):
    """A part of a report. A field this version does not know is dropped, so it is never stored or shown."""
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class Report(Part):
    """What every plugin's report has."""
    _whole = model_validator(mode="before")(whole)

    made_at: str


@dataclass(frozen=True)
class Plugin:
    id: str
    report: type[Report]
    # Seconds after which a report is old, from the report itself.
    old_after: Callable[[dict], int]
    # The records it names (`{"source", "id"}`), whose tasks the board looks up when the page is read.
    records: Callable[[dict], Iterable[dict]] = lambda report: ()


def scope(plugin_id: str) -> str:
    """The one right of a plugin's key. It goes alone (auth.py, scripts/make_token.py)."""
    return f"plugin:{plugin_id}"


def enabled(value, known) -> list[str]:
    """PLUGINS (`sandboxes, usage`) as the ids that are on, in the order of this build. A name nobody knows is nothing."""
    words = set(re.split(r"[,\s]+", value.lower())) if isinstance(value, str) else set()
    return [p for p in known if p in words]


class Refused(Exception):
    """A report that is not taken, and why, in words for whoever sends it."""


_STRING = re.compile(rb'"(?:[^"\\]|\\.)*"', re.S)
MAX_DEPTH = 20


def _too_deep(body: bytes) -> bool:
    """Brackets within brackets past any report's need. Checked before the parser runs: on Workers, deep nesting ends the
    whole isolate instead of raising an error."""
    depth = 0
    for c in _STRING.sub(b"", body):
        if c in b"[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif c in b"]}":
            depth -= 1
    return False


def read(plugin: Plugin, body: bytes, *, now: int) -> tuple[int, dict]:
    """(made_at, the report) of a body, or Refused."""
    if _too_deep(body):
        raise Refused("the report is nested too deep")
    try:
        report = plugin.report.model_validate(json.loads(body))
    except ValidationError as e:
        first = e.errors(include_url=False, include_context=False, include_input=False)[0]
        raise Refused(f"{'.'.join(str(x) for x in first['loc']) or 'report'}: {first['msg']}"[:300]) from None
    except ValueError:
        raise Refused("the report is not JSON") from None
    made_at = parse_ts(report.made_at)
    if made_at > now + CLOCKS_DIFFER:
        raise Refused("made_at: is in the future; check the sender's clock")
    return made_at, report.model_dump(mode="json", exclude_none=True)


STORE_SQL = ("insert into plugin_reports(plugin, made_at, arrived_at, report) values (?, ?, ?, ?) on conflict(plugin) do update set "
             "made_at = excluded.made_at, arrived_at = excluded.arrived_at, report = excluded.report "
             "where excluded.made_at >= plugin_reports.made_at returning plugin")
TASKS_SQL = ("select i.source, i.external_id, t.key from json_each(?) j join items i "
             "on i.source = json_extract(j.value, '$[0]') and i.external_id = json_extract(j.value, '$[1]') "
             "join tasks t on t.id = i.task_id")


async def store(repo, plugin: Plugin, *, made_at: int, report: dict, now: int) -> bool:
    """Keep the report, unless the stored one was made later. Whether it was kept."""
    text = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    return bool(await repo.query(STORE_SQL, (plugin.id, made_at, now, text)))


async def newest(repo, plugin: Plugin) -> dict:
    """What the page is drawn from; `report` is null before the first one."""
    row = await repo.first("select made_at, arrived_at, report from plugin_reports where plugin = ?", (plugin.id,))
    if row is None:
        return {"id": plugin.id, "report": None}
    report = json.loads(row["report"])
    refs = sorted({(r["source"], r["id"]) for r in plugin.records(report)})
    tasks = await repo.query(TASKS_SQL, (json.dumps(refs),)) if refs else []
    return {"id": plugin.id, "made_at": row["made_at"], "arrived_at": row["arrived_at"], "old_after": plugin.old_after(report),
            "report": report, "tasks": [{"source": t["source"], "id": t["external_id"], "key": t["key"]} for t in tasks]}
