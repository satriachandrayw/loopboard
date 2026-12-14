import json

from tests.test_auth import add_token, bearer
from tests.test_reads import H
from tests.test_reads import ask, mk_item, mk_task
from tests.test_reads import mk_epic as seed_epic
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
    async with client_for(app) as c:
        assert (await c.post("/api/mcp", content="{")).status_code == 401
        assert (await c.post("/api/mcp", content="{", headers=ing)).status_code == 403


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
        "get_epic", "get_task", "get_project_tasks", "list_decisions", "get_evidence_gaps"]
    for t in tools:
        assert t["annotations"] == {"readOnlyHint": True, "openWorldHint": False}
        assert t["inputSchema"]["type"] == "object" and t["inputSchema"]["additionalProperties"] is False
        assert 0 < len(t["description"]) < 200
    by = {t["name"]: t["inputSchema"] for t in tools}
    assert by["get_epic"]["required"] == ["key"] and by["get_task"]["required"] == ["key"]
    assert by["get_project_tasks"]["required"] == ["project"]


async def seed_rich_board(repo):
    """Two projects; every tool returns data and every filter changes it."""
    for key in ("DEMO", "SAMPLE"):
        e = await seed_epic(repo, key=f"{key}-E1", project=key, waiting_on="human:owner", last=NOW - 200 * H)
        await mk_task(repo, epic_id=e, summary="ask", waiting_on="human:owner", last=NOW - 200 * H)
        await ask(repo, f"{key}-1", question="Ship it?", answer_how="Reply yes.", ask_kind="decide",
                  reply_code="yes")
        pid = (await repo.first("select id from projects where key=?", (key,)))["id"]
        await mk_item(repo, f"u-{key}", None, "todo", project_id=pid, last=NOW - H)
    e2 = await seed_epic(repo, key="DEMO-E2", project="DEMO", waiting_on="agent:a", last=NOW)
    pid = (await repo.first("select id from projects where key='DEMO'"))["id"]
    tid = (await repo.first("select id from tasks where key='DEMO-1'"))["id"]
    await repo.execute(
        "insert into decisions(reply_code, project_id, task_id, question, options, status, link_how, source, "
        "external_id, created_at, updated_at, status_at, seq) "
        "values('D-1', ?, ?, 'Ship it?', '[\"yes\", \"no\"]', 'open', 'task', 'kanban', 'x', 5, 5, 5, 1)", (pid, tid))
    # An epic and a goal keep the idle task on the default view, so it stalls (the quiet board parks the rest)
    idle = await mk_task(repo, epic_id=e2, summary="idle", waiting_on="agent:a", last=NOW - 200 * H)
    await repo.execute("update tasks set goal = 'Keep it moving' where id = ?", (idle,))


def has_data(tool, data):
    if tool == "get_board":
        return any(c["cards"] for c in data["columns"])
    return bool(data)


async def test_mcp_tools_match_rest(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed_rich_board(repo)
    h = await reader(repo)
    unfiltered = [
        ("list_projects", {}, "/api/projects"),
        ("get_board", {}, "/api/board"),
        ("get_needs_you", {}, "/api/needs-you"),
        ("get_stalled", {}, "/api/stalled"),
        ("get_unfiled", {}, "/api/unfiled"),
        ("get_epic", {"key": "DEMO-E1"}, "/api/epics/DEMO-E1"),
        ("get_task", {"key": "DEMO-1"}, "/api/tasks/DEMO-1"),
        ("get_project_tasks", {"project": "DEMO"}, "/api/projects/DEMO/tasks"),
        ("list_decisions", {"project": "DEMO"}, "/api/projects/DEMO/decisions"),
    ]
    filtered = [
        ("get_board", {"project": "DEMO"}, "/api/board?project=DEMO", "/api/board"),
        ("get_needs_you", {"project": "DEMO"}, "/api/needs-you?project=DEMO", "/api/needs-you"),
        ("get_stalled", {"project": "DEMO"}, "/api/stalled?project=DEMO", "/api/stalled"),
        ("get_unfiled", {"project": "DEMO"}, "/api/unfiled?project=DEMO", "/api/unfiled"),
        ("get_board", {"waiting_on": "human"}, "/api/board?waiting_on=human", "/api/board"),
        ("get_stalled", {"waiting_on": "human"}, "/api/stalled?waiting_on=human", "/api/stalled"),
        ("list_decisions", {"project": "SAMPLE"}, "/api/projects/SAMPLE/decisions",
         "/api/projects/DEMO/decisions"),
    ]

    async def both(tool, args, path):
        rest = await req(client_for, app, h, "GET", path)
        assert rest.status_code == 200, path
        res = (await call(client_for, app, h, tool, args))["result"]
        assert res["isError"] is False, tool
        assert res["structuredContent"] == {"result": rest.json()}, (tool, args)
        assert json.loads(res["content"][0]["text"]) == rest.json(), (tool, args)
        assert has_data(tool, rest.json()), (tool, args)
        return rest.json()

    base = {}
    for tool, args, path in unfiltered:
        base[path] = await both(tool, args, path)
    for tool, args, path, base_path in filtered:
        assert await both(tool, args, path) != base[base_path], (tool, args)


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


async def snapshot(repo):
    names = [r["name"] for r in await repo.query(
        "select name from sqlite_master where type = 'table' order by name")
        if not r["name"].startswith(("sqlite_", "_cf_"))]
    return {n: await repo.query(f"select * from {n} order by rowid") for n in names}


async def test_mcp_tools_do_not_write(make_app, client_for):
    app, repo, _ = await seeded_board(make_app, client_for)
    h = await reader(repo)
    before = await snapshot(repo)
    assert before["events"] and before["tasks"]
    for tool, args in (
        ("list_projects", {}), ("get_board", {}), ("get_needs_you", {}), ("get_stalled", {}),
        ("get_unfiled", {}), ("get_epic", {"key": "DEMO-E1"}), ("get_task", {"key": "DEMO-1"}),
        ("get_project_tasks", {"project": "DEMO"}),
    ):
        assert (await call(client_for, app, h, tool, args))["result"]["isError"] is False
    assert await snapshot(repo) == before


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

    r = await raw(r'{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"get_epic",'
                  r'"arguments":{"key":"\ud800"}}}')
    assert r.status_code == 200 and r.json()["error"]["code"] == -32602
    assert r.json()["error"]["message"].startswith("invalid arguments: ")

    for bad_id in ({}, [], True):
        r = await post(client_for, app, h, {"jsonrpc": "2.0", "id": bad_id, "method": "ping"})
        assert r.status_code == 200 and r.json()["id"] is None
        assert r.json()["error"] == {"code": -32600, "message": "invalid request"}
    r = await raw('{"jsonrpc":"2.0","id":NaN,"method":"ping"}')
    assert r.status_code == 200 and r.json()["id"] is None and r.json()["error"]["code"] == -32600

    r = await raw("[" * 100000)
    assert r.status_code == 200 and r.json()["error"]["code"] == -32700

    r = await raw(r'{"jsonrpc":"2.0","id":"\ud800","method":"tools/call","params":{"name":"\ud800"}}')
    assert r.status_code == 200 and r.json()["error"]["code"] == -32602

    for body in ({"jsonrpc": "2.0", "id": 3, "result": {}},
                 {"jsonrpc": "2.0", "id": 3, "error": {"code": -1, "message": "x"}}):
        r = await post(client_for, app, h, body)
        assert r.status_code == 202 and r.content == b""
    for body in ({"jsonrpc": "2.0", "id": 3}, {"jsonrpc": "2.0", "result": {}},
                 {"jsonrpc": "1.0", "id": 3, "result": {}}):
        r = await post(client_for, app, h, body)
        assert r.status_code == 200 and r.json()["error"]["code"] == -32600

    r = await req(client_for, app, h, "GET", "/api/mcp")
    assert r.status_code == 405


async def test_mcp_evidence_matches_rest(make_app, client_for):
    from tests.test_reads_evidence import seed as seed_evidence

    app, repo = make_app(clock=lambda: NOW)
    await seed_evidence(repo)
    h = await reader(repo)
    base = None
    for args in ({}, {"project": "OPS"}, {"project": "DEMO"}, {"stage": "review"}, {"fixer": "human"},
                 {"fixer": "agent"}, {"project": "DEMO", "stage": "in_progress", "fixer": "agent"}):
        query = "&".join(f"{k}={v}" for k, v in args.items())
        rest = await req(client_for, app, h, "GET", "/api/evidence" + (f"?{query}" if query else ""))
        assert rest.status_code == 200
        res = (await call(client_for, app, h, "get_evidence_gaps", args))["result"]
        assert res["isError"] is False
        assert res["structuredContent"] == {"result": rest.json()}, args
        assert json.loads(res["content"][0]["text"]) == rest.json(), args
        if base is None:
            base = rest.json()
            assert base["rows"]
    bad = await call(client_for, app, h, "get_evidence_gaps", {"stage": "done"})
    assert bad["error"]["code"] == -32602
