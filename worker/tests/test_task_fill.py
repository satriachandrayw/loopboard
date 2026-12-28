"""A task that several records share says what it is about (docs/design-source-text.md, A task that shares an issue)."""
import json

from loopboard import task_fill
from loopboard.model import AUTO_DONE_WHEN
from tests.test_auth import add_token, bearer
from tests.test_ingest import T1, T2, item, mk_epic, post, setup
from tests.test_reads import NOW

LINK = "https://github.com/o/r/issues/8"
BODY = "Uploads stop on slow phones. Buyers give up.\n\nDone when: an upload survives a lost connection."


def issue(**over):
    return item(**{**dict(external_id="o/r#8", title="Uploads stop", url=LINK, project_key="DEMO", own_task=True, body=BODY), **over})


def orca(**over):
    return item(**{**dict(external_id="bot#3", title="Demo: uploads", url=None, project_key="DEMO", own_task=True,
                          claims=["github-issues:o/r#8"], task_done_when="The owner saw an upload finish."), **over})


async def world(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="orca")
    await mk_epic(repo)
    return app, repo, t, await add_token(repo, name="issues", scopes="ingest", source="github-issues")


async def task(repo):
    return await repo.first("select t.* from tasks t join items i on i.task_id = t.id where i.external_id = 'bot#3'")


def text(t):
    return t["goal"], t["description"], t["done_when"], t["text_from_source"]


FILLED = ("Uploads stop on slow phones.", "Uploads stop on slow phones. Buyers give up.", "The owner saw an upload finish.", 1)


async def cron(repo):
    return await task_fill.run(repo, actor="cron", via="cron", now=NOW)


async def test_work_that_says_nothing_shows_its_issues_text(make_app, client_for):
    app, repo, t, ti = await world(make_app, client_for)
    await post(client_for, app, t, [orca(claims=[])], source="orca")  # its task is there before the link is
    assert (await task(repo))["description"].startswith("Created from ")
    await post(client_for, app, t, [orca()], source="orca")
    await post(client_for, app, ti, [issue()], source="github-issues")
    assert text(await task(repo)) == FILLED
    ev = await repo.query("select payload from events where kind = 'task.updated' order by id")
    assert json.loads(ev[-1]["payload"])["from_source"] == "github-issues:o/r#8"
    # Every later sync of either side, and the cron, leave it.
    n = len(ev)
    await post(client_for, app, t, [orca(last_activity_at=T2)], source="orca")
    await post(client_for, app, ti, [issue(last_activity_at=T2)], source="github-issues")
    assert await cron(repo) == 0
    assert text(await task(repo)) == FILLED
    assert len(await repo.query("select id from events where kind = 'task.updated'")) == n
    # The issue's text changes: the task follows it.
    await post(client_for, app, ti, [issue(body="Uploads fail on trains.", last_activity_at=T2)], source="github-issues")
    assert (await task(repo))["goal"] == "Uploads fail on trains."


async def test_a_description_at_the_source_wins(make_app, client_for):
    app, repo, t, ti = await world(make_app, client_for)
    await post(client_for, app, t, [orca(claims=[], task_description="Retry a lost upload.")], source="orca")
    await post(client_for, app, t, [orca(task_description="Retry a lost upload.")], source="orca")
    await post(client_for, app, ti, [issue()], source="github-issues")
    await cron(repo)
    assert text(await task(repo))[:2] == ("Retry a lost upload.", "Retry a lost upload.")


async def test_what_a_person_wrote_is_never_overwritten(make_app, client_for):
    app, repo, t, ti = await world(make_app, client_for)
    await post(client_for, app, t, [orca(claims=[])], source="orca")
    person = bearer(await add_token(repo, name="person", scopes="read,write,human"))
    async with client_for(app) as c:
        r = await c.patch(f"/api/tasks/{(await task(repo))['key']}", json={"description": "Mine."}, headers=person)
        assert r.status_code == 200
    before = text(await task(repo))
    await post(client_for, app, t, [orca()], source="orca")
    await post(client_for, app, ti, [issue()], source="github-issues")
    assert await cron(repo) == 0
    assert text(await task(repo)) == before and before[1] == "Mine."


async def test_two_issues_on_a_task_give_no_text(make_app, client_for):
    """Without a link to one of them, nothing says which one the work is for."""
    app, repo, t, ti = await world(make_app, client_for)
    await post(client_for, app, t, [orca(claims=[])], source="orca")
    key = (await task(repo))["key"]
    await post(client_for, app, ti, [issue(external_id=f"o/r#{n}", own_task=False, task_key=key) for n in (8, 9)], source="github-issues")
    await cron(repo)
    assert (await task(repo))["description"].startswith("Created from ")


async def test_an_issue_with_no_done_when_takes_that_of_the_work_made_for_it(make_app, client_for):
    app, repo, t, ti = await world(make_app, client_for)
    await post(client_for, app, ti, [issue(body="Uploads stop.")], source="github-issues")
    assert (await repo.first("select done_when from tasks"))["done_when"] == AUTO_DONE_WHEN
    await post(client_for, app, t, [orca()], source="orca")
    assert text(await task(repo)) == ("Uploads stop.", "Uploads stop.", "The owner saw an upload finish.", 1)
    await post(client_for, app, ti, [issue(body="Uploads stop.", last_activity_at=T2)], source="github-issues")
    assert (await task(repo))["done_when"] == "The owner saw an upload finish."


async def test_the_cron_fills_what_was_there_before(make_app, client_for):
    app, repo, t, ti = await world(make_app, client_for)
    await post(client_for, app, ti, [issue()], source="github-issues")
    await post(client_for, app, t, [orca(claims=[])], source="orca")
    tid = (await task(repo))["id"]
    await repo.execute("update items set task_id = ? where external_id = 'o/r#8'", (tid,))
    assert (await task(repo))["description"].startswith("Created from ")
    assert await cron(repo) == 1
    assert text(await task(repo)) == FILLED
    assert T1 < T2 and await cron(repo) == 0
