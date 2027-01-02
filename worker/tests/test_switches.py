"""The list of switches: what a connector sends, and what the page makes of it (GitHub issue #136)."""
import json
from datetime import datetime

import pytest

from loopboard import switches
from loopboard.db import Repo
from tests.fakes.d1 import FakeD1
from tests.test_auth import add_token, bearer
from tests.test_reads import mk_task

NOW = int(datetime.fromisoformat("2027-01-05T10:00:00+07:00").timestamp())
PAST, TODAY, LATER = "2027-01-04T14:00+07:00", "2027-01-05T14:00+07:00", "2027-01-12T09:30+07:00"
TEST = {"share": 50, "of": "new visitors", "start": "2026-12-31T00:00+07:00", "result": LATER}


def sw(key, on=False, **over):
    return {"key": key, "on": on, "name": f"Name {key}", "what": f"What {key}.", "kind": "feature", **over}


def rep(*rows, repo="o/shop", project="DEMO", **over):
    return {"repo": repo, "project": project, "state": "read", "switches": list(rows), **over}


def grouped(s, now=NOW):
    return (switches.row("o/shop", s, {}, now) or {}).get("group")


@pytest.mark.parametrize("s, group", [
    (sw("A", True, cleanup="Everyone gets it."), "cleanup"), (sw("A", cleanup="Not used."), "cleanup"),
    (sw("A", True, kind="pause", cleanup="Back."), "cleanup"), (sw("A", True, kind="test", test={**TEST, "start": LATER}, cleanup="No."), "cleanup"),
    (sw("A", True, kind="pause"), "stopped"), (sw("A", kind="pause"), None),
    (sw("A"), "off"), (sw("A", kind="test", test=TEST), "off"), (sw("A", starts=LATER), "off"),
    (sw("A", True, starts=LATER), "starts"), (sw("A", True, starts="2027-01-06"), "starts"), (sw("A", True, kind="test", test={**TEST, "start": TODAY}), "starts"),
    (sw("A", True, kind="test", test=TEST), "testing"), (sw("A", True, kind="test", test=TEST, starts=PAST), "testing"),
    (sw("A", True), "on"), (sw("A", True, starts=PAST), "on"), (sw("A", True, starts="2027-01-05"), "on")])
def test_the_first_rule_that_matches_decides(s, group):
    assert grouped(s) == group


@pytest.mark.parametrize("more, forgotten", [({}, True), ({"since": PAST}, True), ({"on_hold": True}, False), ({"waits_for": "A result"}, False), ({"next": LATER}, False)])
def test_forgotten_is_off_without_a_reason_a_date_or_a_hold(more, forgotten):
    assert switches.row("o/shop", sw("A", **more), {}, NOW)["forgotten"] is forgotten


@pytest.mark.parametrize("s, late, due", [
    (sw("A", next=PAST), True, PAST), (sw("A", next=TODAY), False, TODAY), (sw("A", next="2027-01-05"), False, "2027-01-05"), (sw("A", next="2027-01-04"), True, "2027-01-04"),
    (sw("A", True, kind="pause", next=PAST), True, PAST), (sw("A", next=PAST, cleanup="No."), False, PAST),
    (sw("A", True, kind="test", test=TEST), False, LATER), (sw("A", True, kind="test", test={**TEST, "result": PAST}), True, PAST),
    # The result is in and the question is still to come: nothing is late.
    (sw("A", True, kind="test", next=TODAY, test={**TEST, "result": PAST}), False, TODAY),
    (sw("A", True, kind="test", next=PAST, test=TEST), True, PAST), (sw("A", True, starts=LATER), False, LATER)])
def test_a_date_is_late_once_it_passed_for_the_owner(s, late, due):
    r = switches.row("o/shop", s, {}, NOW)
    assert (r["late"], r["due"]) == (late, switches.moment(due))


def test_a_day_belongs_to_the_owner():
    evening = int(datetime.fromisoformat("2027-01-05T23:59:00+07:00").timestamp())
    s = sw("A", next="2027-01-05")
    assert not switches.row("r", s, {}, evening)["late"] and switches.row("r", s, {}, evening + 60)["late"]
    assert grouped(sw("A", True, starts="2027-01-06"), evening) == "starts" and grouped(sw("A", True, starts="2027-01-06"), evening + 60) == "on"


# --- through the API ---

class Counting(FakeD1):
    def __init__(self):
        super().__init__()
        self.calls = []

    def prepare(self, sql):
        self.calls.append(sql)
        return super().prepare(sql)


class Board:
    def __init__(self, make_app, client_for):
        from loopboard.app import build_app, get_now
        self.db = Counting()
        self.db.apply_migrations()
        self.repo, self.client_for, self.now = Repo(self.db), client_for, NOW
        self.app = build_app(db=self.db)
        self.app.dependency_overrides[get_now] = lambda: self.now

    async def start(self):
        for k, n in (("DEMO", "Demo"), ("SITE", "Site")):
            await self.repo.execute("insert into projects (key, name, created_at) values (?, ?, ?)", (k, n, NOW))
        self.push = bearer(await add_token(self.repo, name="bot", scopes="ingest", source="github"))
        self.read = bearer(await add_token(self.repo, name="ro", scopes="read"))
        return self

    async def send(self, *reports, repos=None, status=200, **body):
        sent = {"source": "github", "items": [], "switches": {"repos": repos or [r["repo"] for r in reports], "reports": list(reports)}, **body}
        async with self.client_for(self.app) as c:
            r = await c.post("/api/ingest", json=sent, headers=self.push)
        assert r.status_code == status, r.text
        return r.json()

    async def page(self, query="?project=DEMO"):
        async with self.client_for(self.app) as c:
            return (await c.get(f"/api/not-live{query}", headers=self.read)).json()

    async def demo(self):
        return (await self.page())["projects"][0]["switches"]


@pytest.fixture
async def board(make_app, client_for):
    return await Board(make_app, client_for).start()


def names(s, group):
    return [r["key"] for r in s["rows"] if r["group"] == group]


async def test_without_any_list_the_answer_is_as_before(board):
    assert "switches" not in (await board.page())["projects"][0]


async def test_every_group_in_its_order_with_its_counts(board):
    got = await board.send(rep(
        sw("HOLD", on_hold=True), sw("NONE", waits_for="A go"), sw("LOST"), sw("LATER", next=LATER, next_is="You get the question"), sw("SOON", next=TODAY, next_is="The agent looks"),
        sw("T", True, kind="test", test=TEST), sw("S", True, starts="2027-01-08"), sw("P", True, kind="pause", since="2027-01-02"), sw("P2", kind="pause"), sw("ON", True),
        sw("C1", cleanup="No.", ended="2027-01-01"), sw("C2", cleanup="No."), sw("C3", True, cleanup="Yes.", careful="Keep it on."), others_on=4))
    assert got["switches"] == 1
    s = await board.demo()
    assert names(s, "off") == ["LOST", "SOON", "LATER", "NONE", "HOLD"] and names(s, "cleanup") == ["C3", "C1", "C2"]
    assert {k: s[k] for k in ("off", "testing", "starts", "stopped", "cleanup", "on", "others_on", "forgotten", "careful")} == {
        "off": 5, "testing": 1, "starts": 1, "stopped": 1, "cleanup": 3, "on": 1, "others_on": 4, "forgotten": 1, "careful": 1}
    assert s["red"] == {"off": 1, "testing": 0, "starts": 0, "stopped": 0, "cleanup": 0}
    assert (s["yours"]["name"], s["yours"]["at"]) == ("Name LATER", switches.moment(LATER)) and s["overdue"] == []
    assert s["result"] == switches.moment(LATER) and s["starts_at"]["day"] and s["stopped_since"]["day"]


async def test_what_needs_a_look_comes_first_in_its_group(board):
    await mk_task(board.repo, summary="T")
    await board.repo.execute("update tasks set status = 'done' where key = 'DEMO-1'")
    await board.send(rep(
        sw("HOLD", on_hold=True), sw("NONE", waits_for="A go"), sw("SOON", next=TODAY), sw("LATER", next=LATER), sw("LOST_B", task="DEMO-1"), sw("LOST_A"),
        sw("CLOSED_DATED", next=TODAY, task="DEMO-1"), sw("CLOSED_HOLD", on_hold=True, task="DEMO-1"), sw("LATE", next=PAST), sw("LATEST", next="2027-01-02", on_hold=True, task="DEMO-1"),
        sw("P_SOON", True, kind="pause", next=TODAY), sw("P_CLOSED", True, kind="pause", waits_for="x", task="DEMO-1"), sw("P_LATE", True, kind="pause", next=PAST),
        sw("T_SOON", True, kind="test", test=TEST), sw("T_LATE", True, kind="test", test={**TEST, "result": PAST}),
        sw("S_SOON", True, starts=TODAY), sw("S_LATE", True, starts=LATER, next=PAST)))
    s = await board.demo()
    assert names(s, "off") == ["LATEST", "LATE", "LOST_A", "LOST_B", "CLOSED_HOLD", "CLOSED_DATED", "SOON", "LATER", "NONE", "HOLD"]
    assert names(s, "stopped") == ["P_LATE", "P_CLOSED", "P_SOON"] and names(s, "testing") == ["T_LATE", "T_SOON"] and names(s, "starts") == ["S_LATE", "S_SOON"]
    for g in ("off", "stopped", "testing", "starts"):  # so a tap on the red count lands on exactly those
        rows = [r["late"] or r["forgotten"] or r["task_closed"] for r in s["rows"] if r["group"] == g]
        assert rows == sorted(rows, reverse=True) and sum(rows) == s["red"][g]


async def test_it_turns_red_by_itself_when_the_date_passes(board):
    await board.send(rep(sw("A", next=TODAY, next_is="You get the question"), sw("T", True, kind="test", next=LATER, next_is="You choose", test=TEST)))
    board.now = NOW + 5 * 3600
    s = await board.demo()
    assert s["red"]["off"] == 1 and [o["name"] for o in s["overdue"]] == ["Name A"]
    assert s["yours"]["name"] == "Name T"


async def test_it_turns_red_when_its_task_is_closed(board):
    for n in range(4):
        await mk_task(board.repo, summary=f"T{n}")
    await board.send(rep(sw("A", waits_for="x", task="DEMO-1"), sw("B", task="DEMO-2", next=LATER), sw("M", waits_for="x", task="DEMO-3"), sw("X", waits_for="x", task="DEMO-99"),
                         sw("ON", True, kind="test", test=TEST, task="DEMO-1")))
    assert (await board.demo())["red"]["off"] == 0
    await board.repo.execute("update tasks set status = 'done' where key = 'DEMO-1'")
    await board.repo.execute("update tasks set status = 'canceled', merged_into = 4 where key = 'DEMO-3'")  # merged: the other one goes on
    s = await board.demo()
    assert {r["key"] for r in s["rows"] if r["task_closed"]} == {"A"} and s["red"] == {**dict.fromkeys(switches.SHOWN, 0), "off": 1}
    tasks = {r["key"]: r["task"] for r in s["rows"]}
    assert tasks["M"]["key"] == "DEMO-4" and tasks["X"] == {"key": "DEMO-99", "title": None, "status": None, "project_key": None}


async def test_a_new_report_replaces_the_old_one_whole(board):
    await board.send(rep(sw("A"), sw("B"), others_on=3))
    await board.send(rep(sw("B", True)))
    s = await board.demo()
    assert s["rows"] == [] and (s["on"], s["others_on"]) == (1, 0)


async def test_a_list_that_cant_be_read_leaves_the_last_one(board):
    await board.send(rep(sw("A")))
    board.now = NOW + 3600
    await board.send(rep(state="failed", problem="The list has a writing error at line 2"))
    s = await board.demo()
    assert names(s, "off") == ["A"] and s["lists"] == [{"repo": "o/shop", "state": "failed", "read_at": NOW, "reported_at": NOW + 3600,
                                                        "problem": "The list has a writing error at line 2", "silent": False}]
    await board.send({**rep(), "state": "none"})  # the file is gone: that empties nothing either
    s = await board.demo()
    assert names(s, "off") == ["A"] and s["lists"][0]["problem"] == "The list is gone from the live branch"
    board.now = NOW + 30 * 3600
    assert (await board.demo())["lists"][0]["silent"] is True
    await board.send(rep(sw("B")))
    s = await board.demo()
    assert names(s, "off") == ["B"] and s["lists"][0]["problem"] is None


async def test_a_broken_entry_keeps_its_last_words(board):
    await board.send(rep(sw("A", waits_for="Old words"), sw("B"), sw("C", True)))
    board.now = NOW + 3600
    await board.send(rep(sw("B"), broken=[{"key": "A", "on": None}, {"key": "C", "on": False}, {"key": "NEW", "on": True}], problem="“Name A”: its kind is wrong, and 2 more"))
    board.now = NOW + 7200
    await board.send(rep(sw("B"), broken=[{"key": "A"}], problem="“Name A”: its kind is wrong"))
    rows = {r["key"]: r for r in (await board.demo())["rows"]}
    assert set(rows) == {"A", "B"} and rows["A"]["waits_for"] == "Old words" and rows["A"]["kept_at"] == NOW and "kept_at" not in rows["B"]


async def test_no_list_yet_and_a_repo_out_of_the_config(board):
    await board.send(rep(sw("A")), {**rep(repo="o/site", project="SITE"), "state": "none"})
    by = {p["key"]: p["switches"] for p in (await board.page("?rows=false"))["projects"]}
    assert by["SITE"] is None and by["DEMO"]["off"] == 1 and "rows" not in by["DEMO"]
    await board.send(repos=["o/site"])
    assert await board.demo() is None
    async with board.client_for(board.app) as c:
        await c.post("/api/ingest", json={"source": "github", "items": [], "switches": {"repos": [], "reports": []}}, headers=board.push)
    assert "switches" not in (await board.page())["projects"][0]


async def test_two_repos_of_one_project_count_together(board):
    await board.send(rep(sw("A"), others_on=1), rep(sw("A", next=LATER), repo="o/app", others_on=2))
    s = await board.demo()
    assert [r["id"] for r in s["rows"]] == ["o/shop:A", "o/app:A"] and s["others_on"] == 3 and len(s["lists"]) == 2


async def test_the_page_and_the_ingest_cost_the_same_however_many_switches(board):
    async def cost(n):
        for x in range(n):
            await mk_task(board.repo, summary="T")
        board.db.calls.clear()
        await board.send(rep(*(sw(f"A{x}", task=f"DEMO-{x + 1}") for x in range(n))))
        sent = len(board.db.calls)
        board.db.calls.clear()
        await board.page()
        return sent, sum("switch_lists" in q or "json_each" in q for q in board.db.calls), len(board.db.calls)
    assert await cost(2) == await cost(250) and (await cost(3))[1] == 2


@pytest.mark.parametrize("bad", [{"value": "secret"}, {"next": "soon"}, {"next": "2027-01-10T10:00"}, {"kind": "flag"}, {"on": "on"}, {"key": "a b"}, {"test": {"share": 101, "of": "x"}}])
async def test_what_is_not_in_the_form_is_refused(board, bad):
    await board.send(rep({**sw("A"), **bad}), status=422)
    assert await board.repo.query("select * from switch_lists") == []


async def test_an_unknown_project_refuses_the_report_and_writes_nothing(board):
    assert "NOPE" in json.dumps(await board.send(rep(sw("A"), project="NOPE"), status=422))


async def test_a_token_in_a_text_is_hidden(board):
    await board.send(rep(sw("A", waits_for="password=hunter2")))
    assert "hunter2" not in json.dumps(await board.page())


async def test_the_status_page_asks_nothing_more(board):
    board.db.calls.clear()
    async with board.client_for(board.app) as c:
        await c.get("/api/projects/DEMO/status", headers=board.read)
    assert not any("switch_lists" in q for q in board.db.calls)
