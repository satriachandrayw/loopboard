# MCP Read Tools Implementation Plan

Status: done, 8 Dec 2026 (3513d8f, `worker/src/loopboard/routes/mcp.py`).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let AI clients read the board through the Model Context Protocol (MCP): one `POST /api/mcp` endpoint that exposes the existing read routes as 8 read-only tools.

**Architecture:** A new router `worker/src/loopboard/routes/mcp.py` speaks MCP's Streamable HTTP transport in its simplest form: stateless JSON-RPC 2.0 over `POST`, one JSON response per request, no sessions, no server-sent events. Each tool calls the same `loopboard.reads` function its REST route calls, so tool output equals the REST response. Auth is unchanged: the route needs scope `read` (a read token or a Cloudflare Access sign-in), like every other read route. No migration, no web change.

**Tech Stack:** Python 3.13 FastAPI on Cloudflare Workers + D1, pytest + httpx ASGI client.

**Spec:** this file. MCP transport reference: modelcontextprotocol.io specification, "Transports → Streamable HTTP" and "Server → Tools".

## Global Constraints

- Route: `POST /api/mcp`, scope `read` (`require("read")`). `GET /api/mcp` and `DELETE /api/mcp` answer `405` (FastAPI's default for an unregistered method is fine). Every response keeps the existing `/api/*` headers (`nosniff`, `no-store`).
- No auth change: `loopboard/auth.py` is not modified. A token without `read` gets `403`; no credentials get `401`, before any JSON-RPC parsing.
- Stateless: the server never sends `Mcp-Session-Id` and ignores one sent by the client. Responses are `Content-Type: application/json`.
- JSON-RPC handling (a single message per request; a JSON array body is refused):
  - Body that isn't valid JSON → HTTP 200, `{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"parse error"}}`.
  - Valid JSON that isn't an object with `"jsonrpc":"2.0"` and a string `method` (arrays included) → HTTP 200, error `-32600` `"invalid request"`, `id` echoed when present else `null`.
  - A message without `id` (a notification, e.g. `notifications/initialized`) → HTTP `202` with an empty body, whatever its method.
  - `initialize` → `result` = `{"protocolVersion": V, "capabilities": {"tools": {"listChanged": false}}, "serverInfo": {"name": "loopboard", "version": "1"}, "instructions": INSTRUCTIONS}` where V is the client's `params.protocolVersion` when it is one of `SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")`, else `"2025-06-18"`. `INSTRUCTIONS` = `"Read-only view of the Loopboard work tracker: projects, epics, tasks and the owner's Needs you list. Nothing here changes the board."`
  - `ping` → `result` = `{}`.
  - `tools/list` → `result` = `{"tools": TOOLS}` (the 8 tools below, in that order). No pagination; `nextCursor` is never sent.
  - `tools/call` with an unknown `params.name` → error `-32602` `"unknown tool: <name>"`. Arguments that fail the tool's schema (wrong type, unknown key, missing required key, bad enum value) → error `-32602` `"invalid arguments: <short reason>"`.
  - Any other method → error `-32601` `"method not found: <method>"`.
- Tools (all `annotations: {"readOnlyHint": true, "openWorldHint": false}`, every `inputSchema` an object with `"additionalProperties": false`):

  | name | arguments | calls |
  |---|---|---|
  | `list_projects` | none | `reads.projects(repo)` |
  | `get_board` | `project?: string`, `waiting_on?: "agent"\|"human"\|"source"` | `reads.board(repo, now=, project_key=, waiting_on=)` |
  | `get_needs_you` | `project?: string` | `reads.needs_you(repo, now=, project_key=)` |
  | `get_stalled` | `project?: string`, `waiting_on?: "agent"\|"human"\|"source"` | `reads.stalled(...)` |
  | `get_unfiled` | `project?: string` | `reads.unfiled(...)` |
  | `get_epic` | `key: string` (required) | `reads.epic_detail(repo, key=, now=)` |
  | `get_task` | `key: string` (required) | `reads.task_detail(repo, key=, now=)` |
  | `get_project_tasks` | `project: string` (required) | `reads.tasks_board(repo, project_key=, now=)` |

  Each tool has a one-sentence `description` in plain words (for example `get_needs_you`: "What is waiting on a human right now: one row per decision, review, release or confirmation, with its question and reply code."). Keep each under 200 characters.
- Tool result: `{"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}], "structuredContent": {"result": data}, "isError": false}`, where `data` is exactly what the matching REST route returns for the same arguments.
- Not found (`get_epic`/`get_task` returning `None`, `get_project_tasks` returning `None`) → a tool result, not a JSON-RPC error: `{"content": [{"type": "text", "text": "epic DEMO-E9 not found"}], "isError": true}` (same wording as the REST 404 detail: `epic {key} not found`, `task {key} not found`, `project {project_key} not found`).
- Repo rules from `docs/plans/2026-11-12-loopboard-v1a.md` Global Constraints still hold: neutral names (`owner`, `DEMO`), no deploy/push, `bash scripts/test.sh` is the gate, and `bash scripts/acceptance-local.sh` must print `ACCEPTANCE PASS`.

## Review Focus

- Auth runs before JSON-RPC: no credentials → 401, an `ingest`-only token → 403, a `read` token → 200 (Task 1 `test_mcp_needs_read_scope`).
- Tool output equals the REST route's JSON for the same seeded board (Task 1 `test_mcp_tools_match_rest`, covering all 8 tools).
- Nothing writes: a `tools/call` of every tool leaves the `events` row count unchanged (Task 1 `test_mcp_tools_do_not_write`).
- Notifications get 202 with an empty body; parse error, invalid request, unknown method, unknown tool and bad arguments each get their pinned code and message (Task 1 `test_mcp_jsonrpc_errors`).
- `initialize` echoes a supported version and falls back to `2025-06-18` otherwise (Task 1 `test_mcp_initialize_version`).

---

### Task 1: `POST /api/mcp` with 8 read tools

**Files:**
- Create: `worker/src/loopboard/routes/mcp.py`
- Modify: `worker/src/loopboard/app.py` (include the new router next to the reads router)
- Create: `worker/tests/test_mcp.py`
- Modify: `docs/api.md` (new section `## MCP (scope \`read\`)` with a `### POST /api/mcp` heading line, the tool table and one example `curl`; `tests/test_api_doc.py` requires the heading)
- Modify: `scripts/acceptance-local.sh` (one `tools/call` of `get_board` with the existing `$RW` token (`curl -s -X POST -H "Authorization: Bearer $RW"`); fail the script unless the reply contains `"isError":false`)

**Interfaces:**
- Consumes: `loopboard.reads` (`projects`, `board`, `needs_you`, `stalled`, `unfiled`, `epic_detail`, `task_detail`, `tasks_board`), `loopboard.app.get_repo/get_now`, `loopboard.auth.require`.
- Produces: `routes/mcp.py` exports `router`, `TOOLS` (list of tool dicts) and `SUPPORTED_VERSIONS`.

- [ ] **Step 1: Write the failing tests** (`worker/tests/test_mcp.py`; reuse `setup`/`mk_project`/`mk_epic`/`req` from `tests/test_writes.py` and `add_token`/`bearer` from `tests/test_auth.py`)

```python
def rpc(method, params=None, id_=1):
    m = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        m["params"] = params
    return m

async def call(client_for, app, h, name, args=None):
    r = await req(client_for, app, h, "POST", "/api/mcp", rpc("tools/call", {"name": name, "arguments": args or {}}))
    assert r.status_code == 200
    return r.json()

async def test_mcp_needs_read_scope(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    async with client_for(app) as c:
        assert (await c.post("/api/mcp", json=rpc("ping"))).status_code == 401
    ing = bearer(await add_token(repo, name="i", scopes="ingest", source="kanban"))
    assert (await req(client_for, app, ing, "POST", "/api/mcp", rpc("ping"))).status_code == 403
    ro = bearer(await add_token(repo, name="ro", scopes="read"))
    r = await req(client_for, app, ro, "POST", "/api/mcp", rpc("ping"))
    assert r.status_code == 200 and r.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert r.headers["x-content-type-options"] == "nosniff" and "mcp-session-id" not in r.headers

async def test_mcp_initialize_version(...):
    # "2025-11-25" and "2025-03-26" are echoed; "1999-01-01" and a missing params → "2025-06-18";
    # result.capabilities == {"tools": {"listChanged": False}}; serverInfo.name == "loopboard"

async def test_mcp_tools_list(...):
    # names in order: list_projects, get_board, get_needs_you, get_stalled, get_unfiled,
    # get_epic, get_task, get_project_tasks; every tool has readOnlyHint True and
    # inputSchema.additionalProperties False; get_epic/get_task require ["key"], get_project_tasks ["project"]

async def test_mcp_tools_match_rest(...):
    # seeded board (project DEMO, epic DEMO-E1, one task DEMO-1 via POST /api/projects/DEMO/tasks)
    # for each (tool, args, rest path): structuredContent.result == GET <rest path>.json()
    # and json.loads(content[0].text) == the same; e.g. ("get_board", {"project": "DEMO"}, "/api/board?project=DEMO"),
    # ("get_epic", {"key": "DEMO-E1"}, "/api/epics/DEMO-E1"), ("get_project_tasks", {"project": "DEMO"}, "/api/projects/DEMO/tasks")

async def test_mcp_not_found_is_tool_error(...):
    # get_epic DEMO-E9 → result.isError True, content[0].text == "epic DEMO-E9 not found";
    # get_task DEMO-99 → "task DEMO-99 not found"; get_project_tasks NOPE → "project NOPE not found"

async def test_mcp_tools_do_not_write(...):
    # count(*) from events before == after calling all 8 tools

async def test_mcp_jsonrpc_errors(...):
    # raw body "{" → 200, error.code -32700, id None
    # [] and {"jsonrpc": "2.0"} → -32600 "invalid request"
    # {"jsonrpc": "2.0", "method": "notifications/initialized"} → 202, body b""
    # rpc("resources/list") → -32601 "method not found: resources/list"
    # tools/call name "drop_board" → -32602 "unknown tool: drop_board"
    # get_board {"waiting_on": "robots"}, get_epic {} and list_projects {"x": 1} → -32602, message starts "invalid arguments: "
    # GET /api/mcp → 405
```

- [ ] **Step 2: Run them and see them fail**

Run: `cd worker && uv run --python 3.13 pytest -q tests/test_mcp.py`
Expected: FAIL (route does not exist: 404/405).

- [ ] **Step 3: Implement** `routes/mcp.py`: read the raw body (`await request.body()`), `json.loads` it inside `try` for the -32700 case, validate the envelope, dispatch on `method`. Validate tool arguments with small per-tool checks or one pydantic model per tool (`extra="forbid"`); turn a `ValidationError` into -32602 with its first error's `msg`. Return `JSONResponse(..., status_code=200)` for every JSON-RPC reply and `Response(status_code=202)` for notifications. Include the router in `app.py`.

- [ ] **Step 4: Docs and acceptance**: add the `docs/api.md` section and the acceptance-script call.

- [ ] **Step 5: Make the whole suite and the acceptance pass**

Run: `bash scripts/test.sh && bash scripts/acceptance-local.sh`
Expected: all suites pass; last line `ACCEPTANCE PASS`.

- [ ] **Step 6: Commit**

```bash
git add worker docs/api.md scripts/acceptance-local.sh
git commit -m "feat(worker): read-only MCP endpoint with 8 board tools"
```

## Out of scope

- Write tools (create/patch epics or tasks, confirm done). Any later write tool needs its own design for who the caller is.
- Sessions, server-sent events, `GET` streams, resources and prompts.
- Deploying, and the Cloudflare Access and MCP portal setup in front of the route (operator steps, not repo code).
