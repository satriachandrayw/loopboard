import json

from tests.test_auth import add_token, bearer
from tests.test_writes import NOW, mk_epic, mk_project, req, setup


def rpc(method, params=None, id_=1):
    m = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        m["params"] = params
    return m


async def post(client_for, app, h, body):
    return await req(client_for, app, h, "POST", "/api/mcp", body)


async def call(client_for, app, h, name, args=None):
    r = await post(client_for, app, h, rpc("tools/call", {"name": name, "arguments": args or {}}))
    assert r.status_code == 200
    return r.json()


async def reader(repo):
    return bearer(await add_token(repo, name="ro", scopes="read"))


async def seeded_board(make_app, client_for):
    app, repo, h = await setup(make_app)
    await mk_project(client_for, app, h)
    await mk_epic(client_for, app, h)
    r = await req(client_for, app, h, "POST", "/api/projects/DEMO/tasks", {
        "summary": "A task", "description": "Do it.", "done_when": "It is done.",
        "owner": "owner", "waiting_on": "agent:a", "epic_key": "DEMO-E1"})
    assert r.status_code == 201
    return app, repo, h


async def test_mcp_needs_read_scope(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    async with client_for(app) as c:
        assert (await c.post("/api/mcp", json=rpc("ping"))).status_code == 401
    ing = bearer(await add_token(repo, name="i", scopes="ingest", source="kanban"))
    assert (await post(client_for, app, ing, rpc("ping"))).status_code == 403
    ro = bearer(await add_token(repo, name="ro", scopes="read"))
    r = await post(client_for, app, ro, rpc("ping"))
    assert r.status_code == 200 and r.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert r.headers["x-content-type-options"] == "nosniff" and "mcp-session-id" not in r.headers
    assert r.headers["content-type"].startswith("application/json")


async def test_mcp_initialize_version(make_app, client_for):
    app, repo, _ = await setup(make_app)
    h = await reader(repo)
    for asked, want in (("2025-11-25", "2025-11-25"), ("2025-03-26", "2025-03-26"),
                        ("2025-06-18", "2025-06-18"), ("1999-01-01", "2025-06-18")):
        r = await post(client_for, app, h, rpc("initialize", {"protocolVersion": asked}))
        res = r.json()["result"]
        assert res["protocolVersion"] == want
        assert res["capabilities"] == {"tools": {"listChanged": False}}
        assert res["serverInfo"] == {"name": "loopboard", "version": "1"}
        assert res["instructions"].startswith("Read-only view of the Loopboard work tracker")
    r = await post(client_for, app, h, rpc("initialize"))
    assert r.json()["result"]["protocolVersion"] == "2025-06-18"


async def test_mcp_tools_list(make_app, client_for):
    app, repo, _ = await setup(make_app)
    h = await reader(repo)
    r = await post(client_for, app, h, rpc("tools/list"))
    res = r.json()["result"]
    assert "nextCursor" not in res
    tools = res["tools"]
    assert [t["name"] for t in tools] == [
        "list_projects", "get_board", "get_needs_you", "get_stalled", "get_unfiled",
        "get_epic", "get_task", "get_project_tasks"]
    for t in tools:
        assert t["annotations"] == {"readOnlyHint": True, "openWorldHint": False}
        assert t["inputSchema"]["type"] == "object" and t["inputSchema"]["additionalProperties"] is False
        assert 0 < len(t["description"]) < 200
    by = {t["name"]: t["inputSchema"] for t in tools}
    assert by["get_epic"]["required"] == ["key"] and by["get_task"]["required"] == ["key"]
    assert by["get_project_tasks"]["required"] == ["project"]


async def test_mcp_tools_match_rest(make_app, client_for):
    app, repo, _ = await seeded_board(make_app, client_for)
    h = await reader(repo)
    cases = [
        ("list_projects", {}, "/api/projects"),
        ("get_board", {"project": "DEMO"}, "/api/board?project=DEMO"),
        ("get_board", {"waiting_on": "agent"}, "/api/board?waiting_on=agent"),
        ("get_needs_you", {"project": "DEMO"}, "/api/needs-you?project=DEMO"),
        ("get_stalled", {"project": "DEMO"}, "/api/stalled?project=DEMO"),
        ("get_unfiled", {"project": "DEMO"}, "/api/unfiled?project=DEMO"),
        ("get_epic", {"key": "DEMO-E1"}, "/api/epics/DEMO-E1"),
        ("get_task", {"key": "DEMO-1"}, "/api/tasks/DEMO-1"),
        ("get_project_tasks", {"project": "DEMO"}, "/api/projects/DEMO/tasks"),
    ]
    for tool, args, path in cases:
        rest = await req(client_for, app, h, "GET", path)
        assert rest.status_code == 200, path
        res = (await call(client_for, app, h, tool, args))["result"]
        assert res["isError"] is False, tool
        assert res["structuredContent"] == {"result": rest.json()}, tool
        assert json.loads(res["content"][0]["text"]) == rest.json(), tool


async def test_mcp_not_found_is_tool_error(make_app, client_for):
    app, repo, _ = await seeded_board(make_app, client_for)
    h = await reader(repo)
    for tool, args, text in (
        ("get_epic", {"key": "DEMO-E9"}, "epic DEMO-E9 not found"),
        ("get_task", {"key": "DEMO-99"}, "task DEMO-99 not found"),
        ("get_project_tasks", {"project": "NOPE"}, "project NOPE not found"),
    ):
        res = (await call(client_for, app, h, tool, args))["result"]
        assert res == {"content": [{"type": "text", "text": text}], "isError": True}


async def test_mcp_tools_do_not_write(make_app, client_for):
    app, repo, _ = await seeded_board(make_app, client_for)
    h = await reader(repo)
    before = await repo.first("select count(*) as n from events")
    for tool, args in (
        ("list_projects", {}), ("get_board", {}), ("get_needs_you", {}), ("get_stalled", {}),
        ("get_unfiled", {}), ("get_epic", {"key": "DEMO-E1"}), ("get_task", {"key": "DEMO-1"}),
        ("get_project_tasks", {"project": "DEMO"}),
    ):
        assert (await call(client_for, app, h, tool, args))["result"]["isError"] is False
    after = await repo.first("select count(*) as n from events")
    assert before["n"] == after["n"]


async def test_mcp_jsonrpc_errors(make_app, client_for):
    app, repo, _ = await setup(make_app)
    h = await reader(repo)

    async def raw(body):
        async with client_for(app) as c:
            return await c.post("/api/mcp", content=body, headers={**h, "Content-Type": "application/json"})

    r = await raw("{")
    assert r.status_code == 200
    assert r.json() == {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}

    for body in ([], {"jsonrpc": "2.0"}):
        r = await post(client_for, app, h, body)
        assert r.status_code == 200
        assert r.json()["error"] == {"code": -32600, "message": "invalid request"}
        assert r.json()["id"] is None
    r = await post(client_for, app, h, {"jsonrpc": "2.0", "id": 7})
    assert r.json()["id"] == 7 and r.json()["error"]["code"] == -32600

    r = await post(client_for, app, h, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status_code == 202 and r.content == b""

    r = await post(client_for, app, h, rpc("resources/list"))
    assert r.json()["error"] == {"code": -32601, "message": "method not found: resources/list"}

    r = await post(client_for, app, h, rpc("tools/call", {"name": "drop_board", "arguments": {}}))
    assert r.json()["error"] == {"code": -32602, "message": "unknown tool: drop_board"}

    for name, args in (("get_board", {"waiting_on": "robots"}), ("get_epic", {}),
                       ("list_projects", {"x": 1}), ("get_task", {"key": 5})):
        r = await post(client_for, app, h, rpc("tools/call", {"name": name, "arguments": args}))
        err = r.json()["error"]
        assert err["code"] == -32602 and err["message"].startswith("invalid arguments: "), name

    r = await req(client_for, app, h, "GET", "/api/mcp")
    assert r.status_code == 405
