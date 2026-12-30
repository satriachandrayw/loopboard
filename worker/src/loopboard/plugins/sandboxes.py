"""The Sandboxes plugin: what runs and what waits on the machines and CI (docs/plugins.md lists the fields)."""
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StrictBool, StrictInt, field_validator, model_validator

from ..model import parse_ts
from ..source_runs import quiet_after
from .base import Part, Plugin, Report


def _time(v: str) -> str:
    parse_ts(v)
    return v


Name = Annotated[str, Field(min_length=1, max_length=200)]
Title = Annotated[str, Field(min_length=1, max_length=500)]
Time = Annotated[str, Field(max_length=40), AfterValidator(_time)]
Url = Annotated[str, Field(max_length=2000, pattern=r"^[Hh][Tt][Tt][Pp][Ss]?://[^\s/]\S*$")]
Minutes = Annotated[float, Field(strict=True, ge=0, le=1_000_000, allow_inf_nan=False)]
PartName = Literal["agents", "ci", "paperclip"]


class Read(Part):
    part: PartName
    ok: StrictBool
    last_good_at: Time | None = None


class Machine(Part):
    name: Name
    open: StrictBool
    closed_why: str | None = Field(default=None, max_length=500)
    places: StrictInt | None = Field(default=None, ge=0, le=1000)
    parts: list[PartName] = Field(max_length=3)


class Record(Part):
    source: Name
    id: Name


class Running(Part):
    part: PartName
    machine: Name
    state: Literal["working", "idle"]
    title: str | None = Field(default=None, max_length=500)
    by: str | None = Field(default=None, max_length=200)
    since: Time
    record: Record | None = None
    url: Url | None = None


class WaitingAgent(Part):
    title: Title
    level: Literal["live", "pr", "new", "draft"]
    by: Name
    since: Time
    record: Record | None = None


class WaitingCi(Part):
    title: Title
    by: Name
    since: Time
    url: Url | None = None


class Waiting(Part):
    agents: list[WaitingAgent] = Field(max_length=500)
    ci: list[WaitingCi] = Field(max_length=500)


class Count(Part):
    made_at: Time
    started: StrictInt = Field(ge=0, le=1_000_000)
    typical_minutes: Minutes | None = None
    longest_minutes: Minutes | None = None

    @model_validator(mode="after")
    def _agrees(self):
        if self.started and (self.typical_minutes is None or self.longest_minutes is None):
            raise ValueError("typical_minutes and longest_minutes are needed when something started")
        return self


class Today(Part):
    agents: Count | None = None
    ci: Count | None = None


class SandboxReport(Report):
    shape: Literal[1]
    made_at: Time
    every_minutes: StrictInt = Field(ge=1, le=1440)
    read: list[Read] = Field(max_length=3)
    machines: list[Machine] = Field(max_length=200)
    running: list[Running] = Field(max_length=500)
    waiting: Waiting
    today: Today = Field(default_factory=Today)

    @field_validator("read")
    @classmethod
    def _once(cls, v):
        if len({r.part for r in v}) != len(v):
            raise ValueError("a part is named twice")
        return v


def _records(report: dict):
    for row in (*report["running"], *report["waiting"]["agents"]):
        if "record" in row:
            yield row["record"]


# Old after the same limit as a source: three missed reports, and never sooner than 15 minutes.
PLUGIN = Plugin(id="sandboxes", report=SandboxReport, old_after=lambda r: quiet_after(r["every_minutes"]), records=_records)
