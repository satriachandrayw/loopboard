"""Every epic of one project for the Epics list (navigation D2, GitHub issue #41).

The list shows a project's open epics first and every other one behind "Show all": backlog, done (also the ones
the board hides after 7 days) and canceled. Each row has its column, stage, progress, how many of its tasks wait on
the owner, and whether it is stalled. The read costs the same few D1 calls whatever the number of epics.
"""
from loopboard import reads
from loopboard.model import DAY
from tests.test_auth import add_token, bearer
from tests.test_reads import NOW, mk_epic, mk_item, mk_task
from tests.test_reads_cost import counting_repo, seed

H = 3600


async def on_you(repo, task_id):
    await repo.execute("update tasks set question = 'Go?', answer_how = 'Reply:' where id = ?", (task_id,))


async def seed_epics(repo):
    busy = await mk_epic(repo, key="DEMO-E1", title="Busy", last=NOW - H)
    a = await mk_task(repo, epic_id=busy, summary="asks", waiting_on="human:owner", last=NOW - H)
    await on_you(repo, a)
    b = await mk_task(repo, epic_id=busy, summary="asks too", waiting_on="human:owner", last=NOW - H)
    await on_you(repo, b)
    await mk_task(repo, epic_id=busy, summary="shipped", status="done", confirmed=NOW - DAY, last=NOW - DAY)
    quiet = await mk_epic(repo, key="DEMO-E2", title="Quiet", last=NOW - 30 * DAY)
    await mk_item(repo, "k-quiet", quiet, "in_progress", last=NOW - 10 * DAY)
    await mk_epic(repo, key="DEMO-E3", title="Parked", manual="backlog", board="backlog", last=NOW - 30 * DAY)
    old = await mk_epic(repo, key="DEMO-E4", title="Old done", last=NOW - 40 * DAY, done_at=NOW - 30 * DAY)
    await mk_task(repo, epic_id=old, summary="done long ago", status="done", confirmed=NOW - 30 * DAY,
                  last=NOW - 30 * DAY)
    await mk_epic(repo, key="DEMO-E5", title="Dropped", manual="canceled", board="canceled", last=NOW - 30 * DAY)
    # another project's epic never shows
    await mk_epic(repo, key="SAMPLE-E1", project="SAMPLE", title="Elsewhere")


async def test_every_epic_of_the_project_with_its_state():
    _, repo = await counting_repo()
    await seed_epics(repo)
    out = await reads.project_epics(repo, project_key="DEMO", now=NOW)
    assert out["project"] == {"key": "DEMO", "name": "DEMO"}
    rows = {e["key"]: (e["title"], e["column"], e["stage"], e["progress"], e["on_you"], e["stalled"])
            for e in out["epics"]}
    assert rows == {
        "DEMO-E1": ("Busy", "in_progress", "build", {"done": 1, "total": 3}, 2, False),
        "DEMO-E2": ("Quiet", "in_progress", "build", {"done": 0, "total": 1}, 0, True),
        "DEMO-E3": ("Parked", "backlog", "build", {"done": 0, "total": 0}, 0, False),
        "DEMO-E4": ("Old done", "done", "build", {"done": 1, "total": 1}, 0, False),
        "DEMO-E5": ("Dropped", "canceled", "build", {"done": 0, "total": 0}, 0, False),
    }
    # in the board's order: by id
    assert [e["key"] for e in out["epics"]] == ["DEMO-E1", "DEMO-E2", "DEMO-E3", "DEMO-E4", "DEMO-E5"]
    assert out["open"] == 2


async def test_an_unknown_project_has_no_epics_read():
    _, repo = await counting_repo()
    await seed_epics(repo)
    assert await reads.project_epics(repo, project_key="NOPE", now=NOW) is None


async def calls(n_epics: int) -> int:
    db, repo = await counting_repo()
    for n in range(1, n_epics + 1):
        e = await mk_epic(repo, key=f"DEMO-E{n}", title=f"e{n}")
        t = await mk_task(repo, epic_id=e, summary=f"t{n}", waiting_on="human:owner")
        await on_you(repo, t)
        await mk_item(repo, f"k{n}", None, "in_progress", task_id=t, filing="epic")
    db.log.clear()
    await reads.project_epics(repo, project_key="DEMO", now=NOW)
    return len(db.log)


async def test_the_read_costs_the_same_whatever_the_number_of_epics():
    assert await calls(1) == await calls(15)
    assert await calls(1) <= 6


async def test_the_route_answers_for_a_reader_and_404s_an_unknown_project(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await seed(repo)
    token = await add_token(repo, scopes="read")
    async with client_for(app) as c:
        ok = await c.get("/api/projects/DEMO/epics", headers=bearer(token))
        missing = await c.get("/api/projects/NOPE/epics", headers=bearer(token))
        anon = await c.get("/api/projects/DEMO/epics")
    assert ok.status_code == 200
    body = ok.json()
    assert body["project"]["key"] == "DEMO" and body["epics"]
    # the board hides done epics after 7 days and canceled ones; the list keeps them all
    board = {c["key"] for col in (await reads.board(repo, now=NOW, project_key="DEMO"))["columns"] for c in col["cards"]}
    assert board < {e["key"] for e in body["epics"]}
    assert missing.status_code == 404
    assert anon.status_code == 401
