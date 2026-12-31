"""What is not on the live branch yet, per project whose repo is released (GitHub issue #119)."""
import importlib.util
import json
from pathlib import Path

from loopboard import not_live, reads
from tests.test_auth import add_token, bearer
from tests.test_ingest import NOW, T1, T2, post, setup
from tests.test_reads import mk_task

MERGED, LATER = "2026-11-12T08:00:00+07:00", "2026-11-12T09:00:00+07:00"
OPENED = "2026-11-10T08:00:00+07:00"


def pr(n, state="waiting", *, project="DEMO", home="DEMO", at=T1, role=None, pull=None, **over):
    d = {"external_id": f"o/app#{n}", "title": f"PR {n}", "status_category": "review", "raw_status": "open", "waiting_on": "human:owner",
         "project_key": project, "last_activity_at": at, "url": f"https://example.test/{n}"}
    if state:
        d |= {"raw_status": "merged", "merged_at": MERGED}
    if home:
        d["release"] = {"project": home, "base": "development", "opened_at": OPENED,
                        **{k: v for k, v in (("state", state), ("role", role), ("pull", pull)) if v}}
    return {**d, **over}


async def mk_project(repo, key, name):
    await repo.execute("insert into projects (key, name, created_at) values (?, ?, ?)", (key, name, NOW))


async def board(make_app, client_for, *items):
    app, repo, t = await setup(make_app, client_for, source="github")
    await mk_project(repo, "DEMO", "DEMO")
    await mk_project(repo, "OTHER", "Other app")
    if items:
        r = await post(client_for, app, t, list(items), source="github")
        assert r.status_code == 200, r.text
    return app, repo, t


async def project(repo, key="DEMO"):
    return (await not_live.view(repo, project_key=key))["projects"][0]


def numbers(rows):
    return [r["number"] for r in rows]


async def line(repo, **kw):
    return [r for r in await reads.needs_you(repo, now=NOW, **kw) if r["kind"] == "release"]


async def test_stages_of_one_repo(make_app, client_for):
    _, repo, _ = await board(
        make_app, client_for,
        pr(1), pr(2, pull=9), pr(9, None, role="release", merge_state="ready"),
        pr(3, None, status_category="in_progress", raw_status="draft", merge_state="draft"),
        pr(4, None, merge_state="checks_running", waiting_on="source:CI"), pr(5, None, merge_state="ready"),
        pr(6, None, merge_state="ready", labels=["on-hold"]), pr(7, None, merge_state="conflict", waiting_on="source:github"), pr(8, None))
    p = await project(repo)
    [r] = p["repos"]
    assert numbers(r["merged"]) == ["#1"] and numbers(r["releases"]) == ["#9"] and numbers(r["releases"][0]["merged"]) == ["#2"]
    assert {x["number"]: x["state"] for x in r["open"]} == {"#3": "draft", "#4": "checks", "#5": "ready", "#6": "on_hold", "#7": "needs_work", "#8": "unread"}
    assert next(x for x in r["open"] if x["number"] == "#7")["need"] == "conflict"
    assert (p["waiting"], p["in_release"], p["open"], p["apart"]) == (2, 1, 6, 0)
    assert p["since"] == r["merged"][0]["at"] and r["open"][0]["at"] == p["open_since"] < p["since"]


async def test_what_users_do_not_get_is_counted_apart(make_app, client_for):
    _, repo, _ = await board(make_app, client_for, pr(1), pr(2, role="back_merge"), pr(3, change_scope="docs"), pr(4, change_scope="tests"),
                             pr(5, "elsewhere"), pr(6, "carried"), pr(7, "live", live_at=LATER), pr(8, None, role="back_merge"))
    p = await project(repo)
    assert (p["waiting"], p["open"], p["apart"], p["elsewhere"]) == (1, 0, 4, 1)
    assert {x["number"]: x["why"] for x in p["repos"][0]["apart"]} == {
        "#2": "back_merge", "#3": "docs", "#4": "tests", "#5": "elsewhere", "#8": "back_merge"}


async def test_the_line_names_the_project_whose_repo_is_released(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await mk_task(repo, project_id=2, summary="Elsewhere")  # OTHER-1
    r = await post(client_for, app, t, [pr(1, project="OTHER", task_key="OTHER-1"), pr(2), pr(3, change_scope="docs")], source="github")
    assert r.status_code == 200, r.text
    [row] = await line(repo)
    assert (row["ref"], row["title"], row["reply_code"]) == ("release:DEMO", "DEMO: 2 merged, waiting for the release", "release demo")
    assert [(i["title"], i.get("why")) for i in row["items"]] == [("PR 1", None), ("PR 2", None), ("PR 3", "docs")]
    assert await line(repo, project_key="OTHER") == [] and len(await line(repo, project_key="DEMO")) == 1
    entry = (await project(repo))["repos"][0]["merged"][0]
    assert entry["task"] == {"key": "OTHER-1", "title": "Elsewhere", "project_key": "OTHER"}
    ask = (await reads.task_detail(repo, key="OTHER-1", now=NOW))["ask"]
    assert ask["reply_code"] == "release demo"


async def test_nothing_for_users_makes_no_line(make_app, client_for):
    _, repo, _ = await board(make_app, client_for, pr(1, role="back_merge"), pr(2, change_scope="tests"))
    assert await line(repo) == []


async def test_it_leaves_by_itself_when_it_is_live(make_app, client_for):
    app, repo, t = await board(make_app, client_for, pr(1), pr(2, change_scope="docs"))
    assert await not_live.held(repo, "github") == ["o/app#1", "o/app#2"]
    await post(client_for, app, t, [pr(1, "live", live_at=LATER), pr(2, "live", live_at=LATER, change_scope="docs")], source="github")
    p = await project(repo)
    assert (p["waiting"], p["apart"], p["repos"]) == (0, 0, []) and await line(repo) == []
    assert await not_live.held(repo, "github") == []


async def test_a_reported_deploy_takes_it_out(make_app, client_for):
    _, repo, _ = await board(make_app, client_for, pr(1))
    await repo.execute("update items set live_at = merged_at + 60")
    assert (await project(repo))["waiting"] == 0


async def test_the_connector_may_ask_what_the_board_holds(make_app, client_for):
    app, _, t = await board(make_app, client_for, pr(1), pr(2, None), pr(3, "live", live_at=LATER), pr(4, None, status_category="canceled", waiting_on=None))
    assert (await post(client_for, app, t, [], source="github")).json()["not_live"] == ["o/app#1", "o/app#2"]


async def test_the_way_is_no_event_and_stays_when_it_is_not_sent(make_app, client_for):
    app, repo, t = await board(make_app, client_for, pr(1))
    n = (await repo.first("select count(*) as n from events"))["n"]
    await post(client_for, app, t, [pr(1, pull=9)], source="github")
    assert (await repo.first("select count(*) as n from events"))["n"] == n
    assert "release" not in json.loads((await repo.first("select payload from events where kind = 'item.created'"))["payload"])
    await post(client_for, app, t, [pr(1, home=None, at=T2)], source="github")
    assert (await repo.first("select release_state, release_pull from items")) == {"release_state": "waiting", "release_pull": 9}


async def test_an_unknown_home_is_refused(make_app, client_for):
    app, _, t = await board(make_app, client_for)
    assert (await post(client_for, app, t, [pr(1, home="NOPE")], source="github")).status_code == 422


async def test_before_the_connector_says_it_todays_rule_holds(make_app, client_for):
    app, repo, t = await board(make_app, client_for)
    await mk_task(repo, summary="A task")
    await post(client_for, app, t, [pr(1, home=None, task_key="DEMO-1"), pr(2, None, home=None)], source="github")
    got = await not_live.view(repo)
    assert got["tracked"] is False and (got["projects"][0]["waiting"], got["projects"][0]["open"]) == (1, 1)
    assert (await line(repo))[0]["title"] == "DEMO: 1 merged, waiting for the release"


async def test_the_summary_lists_the_longest_waiting_first(make_app, client_for):
    app, repo, t = await board(make_app, client_for, pr(1), pr(2, home="OTHER", merged_at="2026-07-08T08:00:00+07:00"))
    await mk_project(repo, "QUIET", "Quiet app")
    ro = bearer(await add_token(repo, name="ro", scopes="read"))
    async with client_for(app) as c:
        got = (await c.get("/api/not-live?rows=false", headers=ro)).json()
        assert [(p["key"], p["waiting"]) for p in got["projects"]] == [("OTHER", 1), ("DEMO", 1), ("QUIET", 0)]
        assert got["waiting"] == 2 and got["tracked"] and "repos" not in got["projects"][0]
        assert (await c.get("/api/not-live?project=NOPE", headers=ro)).status_code == 404
        assert (await c.get("/api/not-live")).status_code == 401
        assert (await c.get("/api/projects/DEMO/status", headers=ro)).json()["not_live"]["waiting"] == 1


# --- scripts/check_not_live.py ---

def script():
    spec = importlib.util.spec_from_file_location("check_not_live", Path(__file__).parents[1] / "scripts" / "check_not_live.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


async def check(tmp_path, capsys, repo, github):
    import sqlite3
    copy = tmp_path / "copy.db"
    copy.unlink(missing_ok=True)
    to = sqlite3.connect(copy)
    repo.db._conn.backup(to)
    to.close()
    (tmp_path / "gh.json").write_text(json.dumps(github))
    code = await script().main([str(copy), str(tmp_path / "gh.json")])
    return code, capsys.readouterr().out


async def test_the_check_prints_every_difference(make_app, client_for, tmp_path, capsys):
    _, repo, _ = await board(make_app, client_for, pr(1), pr(2, change_scope="docs"), pr(3, None, merge_state="ready"), pr(5, "elsewhere"))
    same = [{"number": 1, "state": "MERGED"}, {"number": 2, "state": "MERGED"}, {"number": 3, "state": "OPEN", "isDraft": False}]
    code, out = await check(tmp_path, capsys, repo, {"o/app": same})
    assert code == 0 and "OK  o/app: GitHub 3, board 3 (1 open, 1 merged, 1 merged and counted apart)" in out
    raw = {"ahead": ["a", "c"], "pulls": [
        {"number": 1, "state": "OPEN", "title": "One"}, {"number": 2, "state": "MERGED", "mergeCommit": {"oid": "gone"}},
        {"number": 3, "state": "OPEN", "isDraft": True}, {"number": 4, "state": "MERGED", "mergeCommit": {"oid": "c"}, "title": "Four"}]}
    code, out = await check(tmp_path, capsys, repo, {"o/app": raw, "o/new": []})
    assert code == 1 and out.count("      #") == 4 and out.endswith("4 differences\n")
    assert "#4 is missing on the board: GitHub says merged, not live. Four" in out and "OK  o/new: GitHub 0, board 0" in out


async def test_the_check_says_when_a_file_is_no_board(tmp_path, capsys):
    (tmp_path / "x.db").write_bytes(b"")
    (tmp_path / "gh.json").write_text("{}")
    assert await script().main([str(tmp_path / "x.db"), str(tmp_path / "gh.json")]) == 2
