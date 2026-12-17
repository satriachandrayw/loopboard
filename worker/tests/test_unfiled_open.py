"""GET /api/unfiled lists what the Unfiled screen lists: open items. A merged PR keeps the stored
category `review` until it is live (D19/D23), and merged and live counts as done (derive.effective_category),
so a reader that counts the raw `status_category` must never get one. `?state=all` keeps the closed rows."""
from loopboard import reads
from tests.test_auth import add_token, bearer
from tests.test_ingest import item, mk_epic, post, setup
from tests.test_reads import NOW, mk_item

T0 = "2026-11-12T08:00:00+07:00"


def pr(n, **over):
    """A PR as the GitHub connector sends it."""
    d = dict(external_id=f"acme/app#{n}", title=f"PR {n}", status_category="review", raw_status="open",
             waiting_on="human:owner", project_key="DEMO")
    d.update(over)
    return item(**d)


MERGED_LIVE = dict(raw_status="merged", merged_at=T0, live_at=T0)  # merged into a live branch
MERGED_NOT_LIVE = dict(raw_status="merged", merged_at=T0)  # merged into development, not released


async def unfiled_app(make_app, client_for):
    app, repo, gh = await setup(make_app, client_for, source="github")
    await mk_epic(repo)  # project DEMO
    read = await add_token(repo, name="reader", scopes="read")
    r = await post(client_for, app, gh, [pr(1, **MERGED_LIVE), pr(2), pr(3, **MERGED_NOT_LIVE),
                                         pr(4, status_category="in_progress", raw_status="draft",
                                            waiting_on="agent:coder")], source="github")
    assert r.status_code == 200, r.text
    return app, read


async def get(client_for, app, read, path):
    async with client_for(app) as c:
        return await c.get(path, headers=bearer(read))


async def test_merged_and_live_pr_is_not_listed(make_app, client_for):
    app, read = await unfiled_app(make_app, client_for)
    rows = (await get(client_for, app, read, "/api/unfiled")).json()
    assert sorted(r["external_id"] for r in rows) == ["acme/app#2", "acme/app#3", "acme/app#4"]
    # Every row a raw-status reader sees is really open.
    assert {r["category"] for r in rows} == {"review", "in_progress"}


async def test_state_all_keeps_closed_rows(make_app, client_for):
    app, read = await unfiled_app(make_app, client_for)
    rows = {r["external_id"]: r for r in (await get(client_for, app, read, "/api/unfiled?state=all")).json()}
    assert sorted(rows) == ["acme/app#1", "acme/app#2", "acme/app#3", "acme/app#4"]
    live = rows["acme/app#1"]
    assert (live["status_category"], live["category"]) == ("review", "done") and live["live_at"]


async def test_state_open_is_the_default(make_app, client_for):
    app, read = await unfiled_app(make_app, client_for)
    default = (await get(client_for, app, read, "/api/unfiled")).json()
    assert (await get(client_for, app, read, "/api/unfiled?state=open")).json() == default


async def test_unknown_state_is_refused(make_app, client_for):
    app, read = await unfiled_app(make_app, client_for)
    assert (await get(client_for, app, read, "/api/unfiled?state=done")).status_code == 422


async def test_open_matches_the_screen_rule(repo):
    """Open = effective category open and not live, the rule of the web's isOpenItem and the auto-filer."""
    await mk_epic(repo)
    kept = [await mk_item(repo, ext, None, cat, last=n, merged=m, live=lv)
            for n, (ext, cat, m, lv) in enumerate([("backlog", "backlog", None, None), ("todo", "todo", None, None),
                                                   ("run", "in_progress", None, None),
                                                   ("blocked", "blocked", None, None),
                                                   ("review", "review", None, None),
                                                   ("merged", "review", 5, None)], start=1)]
    await mk_item(repo, "live", None, "review", merged=5, live=6, last=10)
    await mk_item(repo, "done", None, "done", waiting_on=None, last=11)
    await mk_item(repo, "zero", None, "review", merged=5, live=0, last=12)  # live_at 0 is not live
    await mk_item(repo, "odd", None, "todo", live=6, last=13)  # an open category with live_at: not listed
    rows = await reads.unfiled(repo, now=NOW)
    assert [r["external_id"] for r in rows] == ["backlog", "todo", "run", "blocked", "review", "merged", "zero"]
    assert [r["id"] for r in rows][:6] == kept
    assert len(await reads.unfiled(repo, now=NOW, state="all")) == 10

