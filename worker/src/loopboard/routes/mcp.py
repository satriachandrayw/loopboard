"""Read-only MCP endpoint: stateless JSON-RPC 2.0 over POST, one JSON reply per request."""
import json
import math
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from loopboard import reads
from loopboard.app import get_evidence_since, get_format_since, get_now, get_repo
from loopboard.auth import Principal, require
from loopboard.decisions import DECISION_STATUSES

router = APIRouter()

SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
DEFAULT_VERSION = "2025-06-18"
INSTRUCTIONS = (
    "Read-only view of the Loopboard work tracker: projects, epics, tasks and the owner's Needs you list. "
    "Nothing here changes the board."
)

Group = Literal["agent", "human", "source"]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*")
    @classmethod
    def _encodable(cls, v):
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("string is not valid text") from None
        return v


class NoArgs(_Args):
    pass


class BoardArgs(_Args):
    project: str | None = None
    waiting_on: Group | None = None


class ProjectArgs(_Args):
    project: str | None = None


class KeyArgs(_Args):
    key: str


class RequiredProjectArgs(_Args):
    project: str


class EvidenceArgs(_Args):
    project: str | None = None
    stage: Literal["backlog", "ready", "in_progress", "review"] | None = None
    fixer: Literal["agent", "human"] | None = None


DecisionFilter = Literal["decided", "unanswered", *DECISION_STATUSES]


class DecisionArgs(_Args):
    project: str | None = None
    task: str | None = None
    status: DecisionFilter | None = None  # type: ignore[valid-type]
    q: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


_PROJECT = {"type": "string", "description": "Project key, for example DEMO."}
_WAITING = {"type": "string", "enum": ["agent", "human", "source"], "description": "Who the work waits on."}
_KEY = {"type": "string", "description": "Key, for example DEMO-1."}


def _schema(props=None, required=None):
    out = {"type": "object", "properties": props or {}, "additionalProperties": False}
    if required:
        out["required"] = required
    return out


def _tool(name, description, schema):
    return {
        "name": name,
        "description": description,
        "inputSchema": schema,
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    }


TOOLS = [
    _tool("list_projects", "List every project with its key and name.", _schema()),
    _tool("get_board", "The epic board: epics by column, optionally for one project or one waiting-on group.",
          _schema({"project": _PROJECT, "waiting_on": _WAITING})),
    _tool("get_needs_you",
          "What is waiting on a human right now: one row per decision, review, release or confirmation, "
          "with its question and reply code.",
          _schema({"project": _PROJECT})),
    _tool("get_stalled", "Work that has gone quiet, optionally for one project or one waiting-on group.",
          _schema({"project": _PROJECT, "waiting_on": _WAITING})),
    _tool("get_unfiled", "Open linked items that are not filed under any epic or task yet.",
          _schema({"project": _PROJECT})),
    _tool("get_epic", "One epic with its tasks, links and status, by key.", _schema({"key": _KEY}, ["key"])),
    _tool("get_task", "One task with its links, ask and status, by key.", _schema({"key": _KEY}, ["key"])),
    _tool("get_project_tasks", "The task board of one project.", _schema({"project": _PROJECT}, ["project"])),
    _tool("list_decisions",
          "Decision records, newest first: question, options, answer and outcome. Filter by project, task, "
          "status or text.",
          _schema({"project": _PROJECT, "task": _KEY,
                   "status": {"type": "string", "enum": ["decided", "unanswered", *DECISION_STATUSES],
                              "description": "decided = answered, done, failed; unanswered = open, expired, dropped."},
                   "q": {"type": "string", "description": "Text to find in the question or answer."},
                   "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Default 50."}})),
    _tool("get_evidence_gaps",
          "Open tasks missing the evidence their stage needs (tracker issue, design and plan notes, the agent, "
          "a pull request or artifact), by stage.",
          _schema({"project": _PROJECT,
                   "stage": {"type": "string", "enum": ["backlog", "ready", "in_progress", "review"],
                             "description": "Only this stage's rows."},
                   "fixer": {"type": "string", "enum": ["agent", "human"],
                             "description": "human = tasks the owner does himself; agent = the rest."}})),
]

_MODELS = {
    "list_projects": NoArgs,
    "get_board": BoardArgs,
    "get_needs_you": ProjectArgs,
    "get_stalled": BoardArgs,
    "get_unfiled": ProjectArgs,
    "get_epic": KeyArgs,
    "get_task": KeyArgs,
    "get_project_tasks": RequiredProjectArgs,
    "list_decisions": DecisionArgs,
    "get_evidence_gaps": EvidenceArgs,
}


def _valid_id(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, (str, int)):
        return True
    return isinstance(v, float) and math.isfinite(v)


def _reply(payload):
    # ensure_ascii=True: an echoed id or tool name with a lone surrogate must still encode.
    return Response(json.dumps(payload, ensure_ascii=True, allow_nan=False), media_type="application/json")


def _ok(id_, result):
    return _reply({"jsonrpc": "2.0", "id": id_, "result": result})


def _err(id_, code, message):
    return _reply({"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}})


def _tool_error(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _tool_result(data):
    return {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "structuredContent": {"result": data},
        "isError": False,
    }


async def _run(name, a, repo, now, since=None, fsince=None):
    if name == "list_projects":
        return _tool_result(await reads.projects(repo))
    if name == "get_board":
        return _tool_result(await reads.board(repo, now=now, project_key=a.project, waiting_on=a.waiting_on, fsince=fsince))
    if name == "get_needs_you":
        return _tool_result(await reads.needs_you(repo, now=now, project_key=a.project))
    if name == "get_stalled":
        return _tool_result(await reads.stalled(repo, now=now, waiting_on=a.waiting_on, project_key=a.project))
    if name == "get_unfiled":
        return _tool_result(await reads.unfiled(repo, now=now, project_key=a.project, fsince=fsince))
    if name == "get_epic":
        out = await reads.epic_detail(repo, key=a.key, now=now, since=since, fsince=fsince)
        return _tool_result(out) if out is not None else _tool_error(f"epic {a.key} not found")
    if name == "get_task":
        out = await reads.task_detail(repo, key=a.key, now=now, since=since, fsince=fsince)
        return _tool_result(out) if out is not None else _tool_error(f"task {a.key} not found")
    if name == "list_decisions":
        out = await reads.decision_log(repo, project_key=a.project, task_key=a.task, status=a.status, q=a.q,
                                       limit=a.limit)
        if out is None:
            return _tool_error(f"project {a.project} or task {a.task} not found")
        return _tool_result({"decisions": out})
    if name == "get_evidence_gaps":
        return _tool_result(await reads.evidence(repo, now=now, since=since, project_key=a.project, stage=a.stage,
                                                 fixer=a.fixer))
    out = await reads.tasks_board(repo, project_key=a.project, now=now, since=since, fsince=fsince)
    return _tool_result(out) if out is not None else _tool_error(f"project {a.project} not found")


@router.post("/api/mcp")
async def mcp(request: Request, p: Principal = require("read"), repo=Depends(get_repo),
              now: int = Depends(get_now), since: int | None = Depends(get_evidence_since),
              fsince: int | None = Depends(get_format_since)):
    try:
        msg = json.loads(await request.body())
    except (ValueError, RecursionError):  # ValueError includes bad UTF-8; RecursionError is deep nesting
        return _err(None, -32700, "parse error")
    if not isinstance(msg, dict):
        return _err(None, -32600, "invalid request")
    id_ = msg.get("id")
    if "id" in msg and not _valid_id(id_):
        return _err(None, -32600, "invalid request")
    method = msg.get("method")
    if (msg.get("jsonrpc") == "2.0" and "method" not in msg and "id" in msg
            and ("result" in msg or "error" in msg)):
        return Response(status_code=202)  # a client's reply to a server request: accepted, no body
    if msg.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return _err(id_, -32600, "invalid request")
    if "id" not in msg:
        return Response(status_code=202)

    params = msg.get("params")
    if not isinstance(params, dict):
        params = {}

    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if isinstance(asked, str) and asked in SUPPORTED_VERSIONS else DEFAULT_VERSION
        return _ok(id_, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "loopboard", "version": "1"},
            "instructions": INSTRUCTIONS,
        })
    if method == "ping":
        return _ok(id_, {})
    if method == "tools/list":
        return _ok(id_, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        model = _MODELS.get(name) if isinstance(name, str) else None
        if model is None:
            return _err(id_, -32602, f"unknown tool: {name}")
        raw = params.get("arguments")
        try:
            if raw is None:
                raw = {}
            if not isinstance(raw, dict):
                raise ValueError("arguments must be an object")
            args = model.model_validate(raw)
        except ValidationError as e:
            first = e.errors()[0]
            loc = ".".join(str(x) for x in first["loc"])
            return _err(id_, -32602, f"invalid arguments: {loc + ': ' if loc else ''}{first['msg']}")
        except ValueError as e:
            return _err(id_, -32602, f"invalid arguments: {e}")
        return _ok(id_, await _run(name, args, repo, now, since, fsince))
    return _err(id_, -32601, f"method not found: {method}")
