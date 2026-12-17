"""Filing hints on ingest: a PR's branch and the issue numbers its body closes (docs/design-auto-filing.md)."""
import json

from tests.test_ingest import T1, T2, item, post, row, setup


async def test_branch_and_closes_are_stored(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="github")
    r = await post(client_for, app, t, [item(branch="feat/demo-17-loading", closes=[12, 7, 12])], source="github")
    assert r.status_code == 200, r.text
    x = await row(repo)
    assert x["branch"] == "feat/demo-17-loading"
    assert json.loads(x["closes"]) == [7, 12]


async def test_hints_change_on_update_and_stay_when_absent(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="github")
    await post(client_for, app, t, [item(branch="a", closes=[1])], source="github")
    await post(client_for, app, t, [item(last_activity_at=T2, branch="b", closes=[])], source="github")
    x = await row(repo)
    assert (x["branch"], json.loads(x["closes"])) == ("b", [])
    await post(client_for, app, t, [item(last_activity_at=T2, title="renamed")], source="github")
    x = await row(repo)
    assert (x["branch"], x["title"]) == ("b", "renamed")


async def test_items_without_hints_store_null(make_app, client_for):
    app, repo, t = await setup(make_app, client_for)
    await post(client_for, app, t, [item()])
    x = await row(repo)
    assert (x["branch"], x["closes"]) == (None, None)


async def test_hint_limits(make_app, client_for):
    app, repo, t = await setup(make_app, client_for, source="github")
    for bad in ({"branch": "x" * 201}, {"branch": ""}, {"closes": list(range(1, 22))}, {"closes": [0]},
                {"closes": ["7"]}):
        r = await post(client_for, app, t, [item(**bad)], source="github")
        assert r.status_code == 422, bad
    assert await row(repo) is None
    r = await post(client_for, app, t, [item(last_activity_at=T1, branch="x" * 200, closes=list(range(1, 21)))],
                   source="github")
    assert r.status_code == 200
