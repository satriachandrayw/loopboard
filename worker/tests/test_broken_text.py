"""Half of a surrogate pair in a text is replaced, and nothing else in the request is lost (GitHub issue #93)."""
import json

import pytest

from loopboard import kinds
from loopboard.model import ItemIn, whole
from tests.test_auth import add_token, bearer
from tests.test_ingest import NOW, item, mk_epic, row
from tests.test_source_runs import Board

HALF, MARK = "\ud800", "\ufffd"


async def send(client_for, app, token, body, path="/api/ingest"):
    async with client_for(app) as c:
        return await c.post(path, content=json.dumps(body).encode(), headers={**bearer(token), "content-type": "application/json"})


def test_whole_keeps_good_text_and_joins_a_pair_in_two_halves():
    good = {"a": ["\U0001f600 é", 1, None, True], "b": {"c": "x\u0000"}}
    assert whole(good) == good
    assert whole(["a\ud83d", "\ude00b", "\ud83d\ude00", {HALF: HALF}]) == ["a" + MARK, MARK + "b", "\U0001f600", {MARK: MARK}]


@pytest.mark.parametrize("source", sorted(kinds.TODAY))
async def test_the_record_is_stored_and_so_are_the_others(make_app, client_for, source):
    app, repo = make_app(clock=lambda: NOW)
    await mk_epic(repo)
    t = await add_token(repo, name="s", scopes="ingest", source=source)
    line = dict(ref="e1", at="2026-11-12T09:30:00+07:00", by="b" + HALF, kind="comment", text="Said " + HALF)
    bad = item(external_id="bad", title="Cut " + HALF, body="Body " + HALF, owner="o" + HALF, next_step="n" + HALF, labels=["l" + HALF],
               raw_status="r" + HALF, task_description="d" + HALF, task_done_when="w" + HALF, own_task=True, project_key="DEMO", progress=[line])
    r = await send(client_for, app, t, {"source": source, "items": [item(external_id="one"), bad, item(external_id="two")]})
    assert r.status_code == 200, r.text
    got = await row(repo, "bad")
    assert (got["title"], got["body"], got["owner"], got["next_step"], got["raw_status"], got["done_means"]) == (
        "Cut " + MARK, "Body " + MARK, "o" + MARK, "n" + MARK, "r" + MARK, "w" + MARK)
    assert (await repo.first("select text, by from progress")) == {"text": "Said " + MARK, "by": "b" + MARK}
    assert await row(repo, "one") and await row(repo, "two")


def _texts(schema, defs, path=()):
    """Every place in the item's model that takes free text."""
    schema = defs[schema["$ref"].rpartition("/")[2]] if "$ref" in schema else schema
    for s in schema.get("anyOf", ()):
        yield from _texts(s, defs, path)
    if schema.get("type") == "string":
        yield path
    for k, s in schema.get("properties", {}).items():
        yield from _texts(s, defs, (*path, k))
    if schema.get("type") == "array":
        yield from _texts(schema["items"], defs, (*path, 0))


def test_every_text_field_of_an_item_is_covered():
    schema = ItemIn.model_json_schema()
    paths = set(_texts(schema, schema["$defs"]))
    assert len(paths) > 60
    for path in paths:
        v = HALF
        for k in reversed(path):
            v = [v] if k == 0 else {k: v}
        assert HALF not in json.dumps(whole(v), ensure_ascii=False)


async def test_a_projects_notes_and_a_run_report_are_covered_too(make_app, client_for):
    app, repo = make_app(clock=lambda: NOW)
    await mk_epic(repo)
    t = await add_token(repo, name="s", scopes="ingest", source="wiki")
    r = await send(client_for, app, t, {"source": "wiki", "items": [], "contexts": [
        {"project_key": "DEMO", "summary": "S" + HALF, "topics": [{"name": "T" + HALF, "line": HALF + "x"}]}]})
    assert r.status_code == 200 and r.json()["contexts"] == 1, r.text
    r = await send(client_for, app, t, {"contract": 1, "id": "m1", "type": "run.report", "run": {
        "outcome": "partly_good", "skipped": [{"id": "x" + HALF, "reason": "y" + HALF}]}}, "/api/ingest/messages")
    assert r.status_code == 200, r.text


async def test_an_empty_request_says_when_the_last_good_run_was(make_app, client_for):
    b = Board(make_app, client_for)
    await b.key("kanban")
    ask = {"source": "kanban", "items": []}
    assert (await b.call("POST", "/api/ingest", b.keys["kanban"], ask)).json()["last_good_at"] is None
    await b.report("kanban")
    b.now += 500
    await b.report("kanban", "failed", reason="down")
    assert (await b.call("POST", "/api/ingest", b.keys["kanban"], ask)).json()["last_good_at"] == b.now - 500
    assert "last_good_at" not in (await b.call("POST", "/api/ingest", b.keys["kanban"], {**ask, "items": [item()]})).json()
    assert "last_good_at" not in (await b.call("POST", "/api/ingest", b.keys["kanban"], {**ask, "still_open": []})).json()
