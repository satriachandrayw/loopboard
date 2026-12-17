import json
from pathlib import Path

from loopboard import decisions as dm
from tests.test_auth import NOW, access_app, add_token, bearer, claims, sign
from tests.test_reads import mk_epic
from tests.test_reads_decisions import mk_decision

WRANGLER = Path(__file__).resolve().parents[1] / "wrangler.jsonc"
OPTS = ["yes", "no", "later"]


def owner():
    return {"Cf-Access-Jwt-Assertion": sign(claims())}


async def post(client_for, app, h, code, body):
    async with client_for(app) as c:
        return await c.post(f"/api/decisions/{code}/answer", json=body, headers=h)


async def mirror(client_for, app, h, since=0):
    async with client_for(app) as c:
        return (await c.get(f"/api/decisions?since={since}", headers=h)).json()


async def seq_of(repo, code):
    return (await repo.first("select seq from decisions where reply_code = ?", (code,)))["seq"]


async def events(repo):
    return await repo.query("select * from decision_events where kind = 'decision.answered'")


async def setup(make_app, *, options=OPTS, enabled=True):
    app, repo = access_app(lambda **kw: make_app(answer_enabled=enabled, **kw))
    await mk_epic(repo)
    await mk_decision(repo, "D-1", options=json.dumps(options))
    return app, repo


def test_option_letters_are_positions_in_the_options():
    assert dm.PICK_LETTER_RE.fullmatch("a")
    assert [dm.option_index(x, OPTS) for x in ("a", "b", "c", "d", "A", "ab", "", None, 1)] == [
        0, 1, 2, None, None, None, None, None, None]
    assert dm.option_index("f", list("123456")) == 5 and dm.option_index("g", list("1234567")) is None


def test_only_an_open_decision_is_answerable():
    for status in dm.DECISION_STATUSES:
        assert dm.answer_allowed(status, "a", None, OPTS) is (status == "open")
    assert "answered" in dm.answer_refusal("answered", "a", None, OPTS)


def test_allowed_and_refused_answers():
    assert dm.answer_refusal("open", "a", None, OPTS) is None
    assert dm.answer_refusal("open", "b", "because", OPTS) is None
    assert dm.answer_refusal("open", None, "free text", []) is None
    assert dm.answer_refusal("open", None, None, OPTS)
    assert dm.answer_refusal("open", None, "   ", [])
    assert dm.answer_refusal("open", None, "text only", OPTS) is None  # Other: his own words on an options decision
    assert dm.answer_refusal("open", None, "  ", OPTS)  # blank Other text is no answer
    assert dm.answer_refusal("open", None, "x" * (dm.TEXT_MAX + 1), OPTS)
    assert dm.answer_refusal("open", None, "x" * dm.TEXT_MAX, OPTS) is None
    assert dm.answer_refusal("open", "a", None, [])  # no options to pick from
    assert dm.answer_refusal("open", "d", None, OPTS)
    assert dm.answer_refusal("open", None, "x" * (dm.TEXT_MAX + 1), [])
    assert dm.answer_refusal("open", None, "x" * dm.TEXT_MAX, []) is None
    assert dm.clean_answer_text("  hi ") == "hi" and dm.clean_answer_text("  ") is None


def test_answer_value_is_the_text_or_the_option_text():
    assert dm.answer_value("b", None, OPTS) == "no"
    assert dm.answer_value("b", "  because ", OPTS) == "because"
    assert dm.answer_value(None, " free ", []) == "free"


def test_flag_is_off_by_default_in_wrangler():
    assert '"DECISIONS_ANSWER_ENABLED": "false"' in WRANGLER.read_text()


async def test_flag_off_means_the_route_does_not_exist(make_app, client_for):
    for enabled in (None, False):
        app, repo = await setup(make_app, enabled=enabled)
        body = {"option": "a", "expected_seq": 1}
        assert (await post(client_for, app, owner(), "D-1", body)).status_code == 404
        assert (await post(client_for, app, {}, "D-1", body)).status_code == 404
        assert (await repo.first("select status from decisions"))["status"] == "open"
        assert await events(repo) == []


async def test_answer_is_access_only_whatever_the_scopes(make_app, client_for):
    app, repo = await setup(make_app)
    for scopes in ("read", "write", "ingest", "read,write,ingest,human"):
        h = bearer(await add_token(repo, name=f"t-{scopes}", scopes=scopes, source="kanban"))
        r = await post(client_for, app, h, "D-1", {"option": "a", "expected_seq": 1})
        assert r.status_code == 403, scopes
    assert (await repo.first("select status from decisions"))["status"] == "open"
    assert await events(repo) == []


async def test_owner_answers_an_option(make_app, client_for):
    app, repo = await setup(make_app)
    r = await post(client_for, app, owner(), "D-1", {"option": "b", "expected_seq": 1})
    assert r.status_code == 200
    out = r.json()
    assert (out["status"], out["answer"], out["pick"], out["answered_via"], out["answered_at"]) == (
        "answered", "no", None, "loopboard", NOW)  # pick stays the agent's (none here); his choice is the answer
    assert out["answered_by"] == "human:owner@example.com" and out["status_at"] == NOW
    (ev,) = await events(repo)
    assert (ev["via"], ev["actor"], ev["at"]) == ("loopboard", "owner@example.com", NOW)
    assert json.loads(ev["payload"]) == {"option": "b", "text": None, "expected_seq": 1, "who": "owner@example.com"}


async def test_text_only_answer_on_a_decision_with_no_options(make_app, client_for):
    app, repo = await setup(make_app, options=[])
    r = await post(client_for, app, owner(), "D-1", {"text": "  ship it  ", "expected_seq": 1})
    assert r.status_code == 200
    assert (r.json()["answer"], r.json()["pick"], r.json()["status"]) == ("ship it", None, "answered")


async def test_other_answer_on_a_decision_with_options_stores_his_words(make_app, client_for):
    app, repo = await setup(make_app)
    words = "a, but only for the demo project"
    r = await post(client_for, app, owner(), "D-1", {"option": None, "text": f"  {words} ", "expected_seq": 1})
    assert r.status_code == 200
    out = r.json()
    assert (out["status"], out["answer"], out["pick"], out["answered_via"]) == ("answered", words, None, "loopboard")
    (ev,) = await events(repo)
    assert json.loads(ev["payload"])["option"] is None and json.loads(ev["payload"])["text"] == f"  {words} "
    h = bearer(await add_token(repo, name="ro", scopes="read"))
    # The mirror Hermes reads carries his words as the answer, the only answer field it has.
    [row] = [d for d in (await mirror(client_for, app, h))["decisions"] if d["reply_code"] == "D-1"]
    assert (row["status"], row["answer"]) == ("answered", words)


async def test_answered_row_appears_in_the_mirror_after_the_cursor(make_app, client_for):
    app, repo = await setup(make_app)
    await mk_decision(repo, "D-2")
    h = bearer(await add_token(repo, name="ro", scopes="read"))
    cursor = (await mirror(client_for, app, h))["cursor"]
    assert cursor == 2
    assert (await post(client_for, app, owner(), "D-1", {"option": "a", "expected_seq": 1})).status_code == 200
    body = await mirror(client_for, app, h, since=cursor)
    assert [(d["reply_code"], d["status"], d["answer"], d["answered_via"]) for d in body["decisions"]] == [
        ("D-1", "answered", "yes", "loopboard")]
    assert body["cursor"] == 3


async def test_second_answer_is_409_and_the_first_wins(make_app, client_for):
    app, repo = await setup(make_app)
    assert (await post(client_for, app, owner(), "D-1", {"option": "a", "expected_seq": 1})).status_code == 200
    r = await post(client_for, app, owner(), "D-1", {"option": "b", "expected_seq": 1})
    assert r.status_code == 409 and r.json()["error"] == "already_answered"
    assert r.json()["decision"]["answer"] == "yes"
    row = await repo.first("select answer, pick from decisions")
    assert (row["answer"], row["pick"]) == ("yes", None) and len(await events(repo)) == 1


async def test_an_answer_keeps_the_agents_pick(make_app, client_for):
    # pick is the agent's recommendation: answering with another option, his own words, or by the relay never
    # moves or clears it. His choice is the answer (and the decision.answered event's option).
    cases = [({"option": "a", "expected_seq": 1}, "owner", "yes"),
             ({"option": None, "text": "neither", "expected_seq": 1}, "owner", "neither"),
             ({"option": "c", "answered_by": "human:owner"}, "relay", "later")]
    for body, who, answer in cases:
        app, repo = await setup(make_app)
        await repo.execute("update decisions set pick = 'b' where reply_code = 'D-1'")
        h = owner() if who == "owner" else await relay(repo)
        r = await post(client_for, app, h, "D-1", body)
        assert r.status_code == 200, (body, r.text)
        assert (r.json()["answer"], r.json()["pick"]) == (answer, "b"), body
        row = await repo.first("select answer, pick from decisions")
        assert (row["answer"], row["pick"]) == (answer, "b"), body


async def test_stale_seq_on_an_open_decision_is_409_and_writes_nothing(make_app, client_for):
    app, repo = await setup(make_app)
    r = await post(client_for, app, owner(), "D-1", {"option": "a", "expected_seq": 0})
    assert r.status_code == 409 and r.json()["error"] == "stale_seq" and r.json()["seq"] == 1
    row = await repo.first("select status, answer, seq from decisions")
    assert (row["status"], row["answer"], row["seq"]) == ("open", None, 1)
    assert await events(repo) == []


async def test_unknown_code_and_bad_input(make_app, client_for):
    app, repo = await setup(make_app)
    assert (await post(client_for, app, owner(), "NOPE", {"option": "a", "expected_seq": 1})).status_code == 404
    for body in (
        {"expected_seq": 1},                                  # nothing to answer with
        {"option": None, "text": "   ", "expected_seq": 1},   # blank Other text
        {"option": None, "text": "x" * 301, "expected_seq": 1},  # Other text over the limit
        {"option": "z", "expected_seq": 1},                   # no such option
        {"option": "a", "text": "x" * 301, "expected_seq": 1},
        {"option": "a"},                                      # expected_seq missing
        {"option": "a", "expected_seq": -1},
        {"option": "a", "expected_seq": 1, "extra": 1},       # extra fields refused
    ):
        assert (await post(client_for, app, owner(), "D-1", body)).status_code == 422, body
    assert (await repo.first("select status from decisions"))["status"] == "open"
    assert await events(repo) == []


async def relay(repo, name="relay", scopes="answer:relay"):
    return bearer(await add_token(repo, name=name, scopes=scopes))


async def test_relay_answers_via_telegram_with_the_attested_human(make_app, client_for):
    app, repo = await setup(make_app)
    h = await relay(repo)
    r = await post(client_for, app, h, "D-1", {"option": "a", "answered_by": "human:owner", "expected_seq": 1})
    assert r.status_code == 200
    out = r.json()
    assert (out["status"], out["answered_via"], out["answered_by"]) == ("answered", "telegram", "human:owner")
    (ev,) = await events(repo)
    assert (ev["via"], ev["actor"]) == ("telegram", "relay")
    assert json.loads(ev["payload"])["who"] == "owner"


async def test_relay_may_omit_expected_seq_and_the_cas_is_status_only(make_app, client_for):
    app, repo = await setup(make_app)
    h = await relay(repo)
    body = {"option": "a", "answered_by": "human:owner"}
    assert (await post(client_for, app, h, "D-1", body)).status_code == 200
    assert (await post(client_for, app, h, "D-1", body)).status_code == 409


async def test_relay_without_seq_on_open_decision_answers_once(make_app, client_for):
    app, repo = await setup(make_app)
    h = await relay(repo)
    body = {"option": "b", "answered_by": "human:owner"}
    assert (await post(client_for, app, h, "D-1", body)).status_code == 200
    r = await post(client_for, app, h, "D-1", {"option": "c", "answered_by": "human:owner"})
    assert r.status_code == 409 and r.json()["error"] == "already_answered"
    assert len(await events(repo)) == 1


async def test_relay_sent_seq_is_still_checked(make_app, client_for):
    app, repo = await setup(make_app)
    h = await relay(repo)
    r = await post(client_for, app, h, "D-1", {"option": "a", "answered_by": "human:owner", "expected_seq": 99})
    assert r.status_code == 409 and r.json()["error"] == "stale_seq"
    assert (await repo.first("select status from decisions"))["status"] == "open"
    assert await events(repo) == []


async def test_relay_answered_by_is_required_and_must_be_human_form(make_app, client_for):
    app, repo = await setup(make_app)
    h = await relay(repo)
    r = await post(client_for, app, h, "D-1", {"option": "a"})
    assert r.status_code == 422
    for bad in ("owner", "human:", "human: owner", "bot:owner", "human:" + "x" * 80, " human:owner"):
        r = await post(client_for, app, h, "D-1", {"option": "a", "answered_by": bad})
        assert r.status_code == 422, bad
    assert (await repo.first("select status from decisions"))["status"] == "open"
    assert await events(repo) == []


async def test_access_refuses_answered_by_and_still_needs_expected_seq(make_app, client_for):
    app, repo = await setup(make_app)
    r = await post(client_for, app, owner(), "D-1", {"option": "a", "expected_seq": 1, "answered_by": "human:owner"})
    assert r.status_code == 422
    r = await post(client_for, app, owner(), "D-1", {"option": "a"})
    assert r.status_code == 422
    assert (await repo.first("select status from decisions"))["status"] == "open"


async def test_first_answer_wins_across_loopboard_and_telegram(make_app, client_for):
    app, repo = await setup(make_app)
    assert (await post(client_for, app, owner(), "D-1", {"option": "a", "expected_seq": 1})).status_code == 200
    r = await post(client_for, app, await relay(repo), "D-1", {"option": "b", "answered_by": "human:owner"})
    assert r.status_code == 409
    assert r.json()["decision"]["answered_via"] == "loopboard"
    assert len(await events(repo)) == 1


async def test_first_answer_wins_telegram_first(make_app, client_for):
    app, repo = await setup(make_app)
    r = await post(client_for, app, await relay(repo), "D-1", {"option": "a", "answered_by": "human:owner"})
    assert r.status_code == 200
    r = await post(client_for, app, owner(), "D-1", {"option": "b", "expected_seq": 1})
    assert r.status_code == 409
    assert r.json()["decision"]["answered_via"] == "telegram"
    assert len(await events(repo)) == 1


async def test_relay_flag_off_is_404(make_app, client_for):
    app, repo = await setup(make_app, enabled=False)
    r = await post(client_for, app, await relay(repo), "D-1", {"option": "a", "answered_by": "human:owner"})
    assert r.status_code == 404
    assert (await repo.first("select status from decisions"))["status"] == "open"


async def test_only_the_bare_relay_token_is_accepted(make_app, client_for):
    app, repo = await setup(make_app)
    for scopes in ("read", "write", "human", "decision:ack", "read,write", "read,write,human", "ingest",
                   "read,write,ingest,decision:ack,human,answer:relay"):
        h = bearer(await add_token(repo, name=f"t-{scopes}", scopes=scopes, source="kanban" if scopes == "ingest" else None))
        r = await post(client_for, app, h, "D-1", {"option": "a", "answered_by": "human:owner", "expected_seq": 1})
        assert r.status_code == 403, scopes
    assert (await repo.first("select status from decisions"))["status"] == "open"
    assert await events(repo) == []


async def test_owner_answer_to_a_decision_owned_by_its_source_is_refused(make_app, client_for):
    """A decision whose target is a Kanban card, a Paperclip issue or a GitHub PR is answered there: nothing carries
    a Loopboard answer to it, so the owner gets 409 answer_at_source and nothing is written. The relay (a Telegram
    answer, forwarded to the asking thread at once) still answers."""
    app, repo = await setup(make_app)
    await repo.execute("update decisions set target = 'kanban:t_abc12345'")
    before = await seq_of(repo, "D-1")
    r = await post(client_for, app, owner(), "D-1", {"option": "a", "expected_seq": before})
    assert r.status_code == 409 and r.json()["error"] == "answer_at_source"
    assert r.json()["decision"]["answer_at"] == {"source": "kanban", "ref": "t_abc12345", "url": None}
    assert await seq_of(repo, "D-1") == before and await events(repo) == []
    h = await relay(repo)
    r = await post(client_for, app, h, "D-1", {"option": "a", "answered_by": "human:owner"})
    assert r.status_code == 200 and r.json()["answered_via"] == "telegram"


async def test_owner_answers_a_hermes_ask_whose_answer_is_also_posted_to_a_pr(make_app, client_for):
    """A Hermes ask registered with on_answer=github:... (source hermes-asks) is not owned by that PR: Hermes posts
    the answer there after delivery, but the asking agent needs it from Loopboard. The owner's answer is taken."""
    app, repo = access_app(lambda **kw: make_app(answer_enabled=True, **kw))
    await mk_epic(repo)
    await mk_decision(repo, "D-1", options=json.dumps(OPTS), source="hermes-asks")
    await repo.execute("update decisions set target = 'github:o/r#1'")
    r = await post(client_for, app, owner(), "D-1", {"option": "b", "expected_seq": await seq_of(repo, "D-1")})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["answer"], out["answered_via"]) == ("answered", "no", "loopboard")
    assert out["answer_at"] is None
    assert out["answer_posted_to"] == {"source": "github", "ref": "o/r#1", "url": "https://github.com/o/r/issues/1"}
    assert len(await events(repo)) == 1
