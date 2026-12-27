"""What each of today's sources is, and what the screens are told about it."""
import re
from pathlib import Path

import pytest

from loopboard import kinds

WEB = Path(__file__).parents[2] / "web/src/test/asServed.ts"
IDS = {"github": "acme/app#7", "github-issues": "acme/app#8", "kanban": "t_1", "orca": "bot#7", "paperclip": "OPS-1", "hermes-asks": "D-1",
       "asks": "D-2", "hermes-threads": "12", "wiki": "x"}


def rec(source, **more):
    return {"source": source, "external_id": IDS.get(source, "W-1"), "record_kind": None, **more}


def test_the_web_fixtures_say_what_the_worker_says():
    text = WEB.read_text()
    table = dict(re.findall(r"^  '?([a-z-]+)'?: \{ (kind: .*?) \},$", text, re.M))
    assert set(table) == set(kinds.TODAY)
    for name, says in table.items():
        want = {**kinds.for_screen(rec(name)), **({"queue": q} if (q := kinds.queue(rec(name))) else {})}
        assert dict((k, v.strip("'") if v != "true" else True) for k, v in re.findall(r"(\w+): ('[\w]+'|true)", says)) == want, name


def test_a_session_of_an_item_is_a_run_and_an_approval_is_no_agent_work():
    assert kinds.kind(rec("orca", external_id="bot#7/ctx_1")) == "run"
    approval = rec("paperclip", external_id="approval:1")
    assert not kinds.agent_work(approval) and not kinds.takes_notes(approval) and kinds.agent_work(rec("paperclip"))


@pytest.mark.parametrize("kind", kinds.KINDS)
def test_a_record_of_the_gateway_is_what_it_says(kind):
    r = rec("desk", record_kind=kind)
    assert kinds.kind(r) == kind and kinds.queue(r) is None and not kinds.takes_notes(r)
    assert kinds.tracked(r) == kinds.seen_working(r) == (kind in kinds.WORKING)
    for name in kinds.TODAY:  # a source that moved to the gateway: nothing comes from its name
        moved = rec(name, record_kind=kind)
        assert kinds.kind(moved) == kind and kinds.queue(moved) is None and kinds.for_screen(moved) == kinds.for_screen(r)
        assert not kinds.takes_notes(moved) and not kinds.reviewed_here(moved) and kinds.of(moved) == kinds.of(r)


def test_an_unknown_name_that_posts_as_today_is_plain_work():
    r = rec("elsewhere")
    assert kinds.for_screen(r) == {"kind": "work"} and not kinds.tracked(r) and not kinds.agent_work(r)


async def test_the_sql_says_the_same_as_the_code(repo):
    rows = [(s, k) for s in [*kinds.TODAY, "desk"] for k in (None, *kinds.KINDS)]
    for n, (s, k) in enumerate(rows):
        await repo.execute("insert into items(source, external_id, title, status_category, last_activity_at, created_at, updated_at, filing, record_kind) "
                           "values (?, ?, 't', 'todo', 1, 1, 1, 'unfiled', ?)", (s, str(n), k))
    items = await repo.query("select * from items i")
    for asked in (("request",), ("question", "context"), ("change",)):
        is_ = {r["id"] for r in await repo.query(f"select i.id from items i where {kinds.sql_is('i', *asked)}")}
        assert is_ == {i["id"] for i in items if kinds.is_(i, *asked)}
        not_ = {r["id"] for r in await repo.query(f"select i.id from items i where {kinds.sql_not('i', *asked)}")}
        assert not_ == {i["id"] for i in items} - is_


async def test_a_new_column_of_items_is_read_with_a_task_or_left_out_on_purpose(repo):
    from loopboard.reads import LINK_COLUMNS, UNREAD
    assert sorted(r["name"] for r in await repo.query("select name from pragma_table_info('items')")) == sorted(LINK_COLUMNS + UNREAD)
