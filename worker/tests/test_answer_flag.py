import json

from tests.test_auth import access_app, add_token, bearer, claims, sign
from tests.test_reads import mk_epic
from tests.test_reads_decisions import mk_decision


def owner():
    return {"Cf-Access-Jwt-Assertion": sign(claims())}


async def health(client_for, app, headers):
    async with client_for(app) as c:
        return (await c.get("/api/health", headers=headers)).json()


async def test_health_reports_answer_enabled_to_the_owner_when_the_flag_is_on(make_app, client_for):
    app, _ = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    assert (await health(client_for, app, owner()))["answer_enabled"] is True


async def test_health_reports_answer_enabled_false_when_the_flag_is_off(make_app, client_for):
    for flag in (None, False):
        app, _ = access_app(lambda **kw: make_app(answer_enabled=flag, **kw))
        assert (await health(client_for, app, owner()))["answer_enabled"] is False


async def test_health_never_reports_answer_enabled_to_a_token(make_app, client_for):
    app, repo = make_app(answer_enabled=True)
    t = await add_token(repo, name="bot", scopes="read,write")
    assert (await health(client_for, app, bearer(t)))["answer_enabled"] is False


async def test_get_one_decision_carries_its_seq(make_app, client_for):
    app, repo = make_app()
    await mk_epic(repo)
    await mk_decision(repo, "D-1", options=json.dumps(["yes", "no"]))
    t = await add_token(repo, name="bot", scopes="read")
    async with client_for(app) as c:
        body = (await c.get("/api/decisions/D-1", headers=bearer(t))).json()
    row = await repo.first("select seq from decisions where reply_code = ?", ("D-1",))
    assert body["seq"] == row["seq"]
