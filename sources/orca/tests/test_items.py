"""What one run reads of all bots, and the records it makes of it. The old script's own words and order are compared on real boards in
moving/tests/test_orca_moves.py; here is what only this connector does."""
import time

import pytest
from contract_kit import schema
from items import LIFE_EVERY, Reader, sign
from talk import SourceFailed, stamped


def pull(n, repo="acme/app"):
    return {"kind": "pr", "ref": f"{repo}#{n}"}


def run(ref, state="working", **more):
    return {"kind": "dispatch", "ref": ref, "latest": None, "title": "Build it", "state": state, "agent": "claude", "startedAt": 1799991000000, "settledAt": None, "report": None, **more}


def works(here, ref, seen=None, activity="working", live="live"):
    here.w.change(lambda w: w["workers"].update({ref: {"liveness": live, "activity": activity, "workspace": "repo-1::/x", "seen": int((seen or time.time()) * 1000)}}))


# --- one listing for all bots (point 1) ---

def test_all_bots_are_one_listing_and_a_new_one_needs_nothing(here):
    here.w.item(1, "Helper")
    here.w.item(2, "Second")
    found = here.read()
    assert [(r["id"], r["shown_as"], r["owner"]) for r in found.records] == [("1", "helper#1", "agent:helper"), ("2", "second#2", "agent:second")] and found.complete
    here.w.bot("third")
    here.w.item(3, "Third")
    found = here.read()
    assert [r["shown_as"] for r in found.records] == ["helper#1", "second#2", "third#3"] and found.complete


def test_a_bot_that_cannot_be_read_closes_nothing_not_even_an_item_that_went_to_it(here):
    for n, b in ((1, "Helper"), (2, "Helper"), (3, "Second")):
        here.w.item(n, b)
    here.read()
    here.w.item(2, "Second")  # handed over to the bot that now fails
    here.w.faults(bots=["Second"])
    found = here.read()
    assert [r["id"] for r in found.records] == ["1"] and not found.complete
    assert found.quiet == {"2", "3"} and "bot second" in found.skipped
    here.w.faults()
    found = here.read()
    assert found.complete and {r["id"]: r["shown_as"] for r in found.records} == {"1": "helper#1", "2": "second#2", "3": "second#3"}


@pytest.mark.parametrize("how", ["broken file", "same name twice", "no folder"])
def test_a_bot_whose_folder_cannot_be_used_makes_the_listing_incomplete(here, how):
    here.w.item(1, "Helper")
    if how == "broken file":
        (here.w.bots / "second" / "bot.json").write_text("{")
    elif how == "same name twice":
        here.w.bot("Second")
    else:
        here.w.item(2, "Second")
        here.read()
        (here.w.bots / "second").rename(here.w.folder / "away")
        here.w.change(lambda w: w.update(only_listed=["Second", "On another computer"]))
    found = here.read()
    assert not found.complete and found.skipped and [r["id"] for r in found.records] == ["1"]


def test_no_bot_at_all_is_a_failed_run(here):
    here.w.item(1, "Helper")
    here.w.faults(bots=["Helper", "Second"])
    with pytest.raises(SourceFailed):
        here.read()
    here.w.faults()
    here.w.bots.rename(here.w.bots.with_name("away"))
    with pytest.raises(SourceFailed):
        here.read()


def test_a_bots_name_in_the_ids_comes_from_its_folder_or_the_settings(here):
    here.w.item(1, "Helper")
    here.w.bot("helper", "Renamed")
    here.w.item(1, "Renamed")
    assert here.record("1")["shown_as"] == "helper#1"
    here.config.write_text(here.config.read_text() + '[orca.prefixes]\nhelper = "hand"\n')
    assert here.record("1")["shown_as"] == "hand#1"


def test_a_bot_of_another_computer_and_one_that_was_deleted_say_nothing(here):
    here.w.item(1, "Helper")
    here.w.item(2, "Second")
    here.w.change(lambda w: w.update(only_listed=["On another computer"]))
    assert here.read().complete
    (here.w.bots / "second").rename(here.w.folder / "away")
    found = here.read()
    assert found.complete and [r["id"] for r in found.records] == ["1"] and not found.skipped


def test_an_item_that_changes_while_the_pages_are_read_is_not_missed(here):
    """The list has the newest change first: the last item moves to the first page, which was read already."""
    def fill(w):
        for n in range(1, 251):
            w["items"][str(n)] = {"number": n, "title": f"Item {n}", "status": "planned", "links": [], "createdAt": 1, "updatedAt": n * 1000, "lastActivityAt": 1000, "closedAt": None, "bot": "Helper"}
            w["events"][str(n)] = []
        w["moves"] = [3]
    here.w.change(fill)
    found = here.read()
    assert {r["id"] for r in found.records} == {str(n) for n in range(1, 251)} and found.complete and len(found.records) == 250


@pytest.mark.parametrize("how", ["between two lists", "gone"])
def test_an_item_in_no_list_is_closed_only_when_orca_no_longer_has_it(here, how):
    """The bots are read one after the other. An item that goes from the second to the first in between is in neither list."""
    here.w.item(1, "Helper")
    here.w.item(2, "Second", links=[run("ctx_a", "completed", settledAt=1799992000000), pull(1)])
    here.read()
    if how == "gone":
        here.w.change(lambda w: (w["items"].pop("2"), w["events"].pop("2")))
        found = here.read()
        assert found.complete and not found.quiet and [r["id"] for r in found.records] == ["1"]
        return
    real = Reader._list

    def read(self, b):
        rows = real(self, b)
        if b.name == "Helper":
            here.w.item(2, "Helper")
        return rows
    Reader._list = read
    try:
        found = here.read()
    finally:
        Reader._list = real
    assert [r["id"] for r in found.records] == ["1"] and found.quiet == {"2", "2/ctx_a"} and not found.skipped
    assert here.record("2")["shown_as"] == "helper#2"


def test_a_list_that_comes_back_empty_closes_nothing(here):
    for n in range(1, 31):
        here.w.item(n, "Helper" if n < 5 else "Second")
    here.read()
    real = Reader._list
    Reader._list = lambda self, b: [] if b.name == "Second" else real(self, b)
    try:
        for _ in range(2):
            found = here.read()
            assert found.quiet == {str(n) for n in range(5, 31)} and "the lists of items" in found.skipped
    finally:
        Reader._list = real


# --- ids (point 2) ---

def test_an_item_that_changes_hands_keeps_its_id_and_a_new_bot_changes_no_other_record(here):
    here.w.item(7, "Helper", links=[run("ctx_a", "completed", settledAt=1799992000000), pull(1)])
    before = {r["id"]: r for r in here.read().records}
    assert set(before) == {"7", "7/ctx_a"} and before["7"]["addresses"] == ["orca:helper#7", "orca:second#7"]
    here.w.bot("third")
    assert {r["id"]: r for r in here.read().records} == before
    here.w.item(7, "Second", lastActivityAt=before and here.w.read()["items"]["7"]["lastActivityAt"])
    after = {r["id"]: r for r in here.read().records}
    assert {i: r["shown_as"] for i, r in after.items()} == {"7": "second#7", "7/ctx_a": "second#7/ctx_a"}


def test_a_run_orca_dropped_stays_as_the_board_has_it(here):
    here.w.item(7, "Helper", links=[run("ctx_a", "missing", title=None), pull(1)])
    found = here.read()
    assert [r["id"] for r in found.records] == ["7"] and found.quiet == {"7/ctx_a"} and not found.skipped
    assert {"type": "worked_by", "to": "run:ctx_a"} in found.records[0]["links"]


def test_an_item_that_cannot_be_read_leaves_its_runs_alone_too(here):
    here.w.item(7, "Helper", links=[run("ctx_a", "completed", settledAt=1799992000000), pull(1)])
    here.w.item(8, "Helper")
    here.read()
    here.w.item(7, status="paused")
    found = here.read()
    assert found.unread == {"7": "unknown status: paused"} and found.quiet == {"7/ctx_a"} and found.complete and found.skipped == {"helper#7": "unknown status: paused"}


def test_a_worker_that_cannot_be_read_never_moves_its_item_to_another_project(here):
    here.w.change(lambda w: w["repos"].append({"id": "repo-1", "gitRemoteIdentity": {"canonicalKey": "github.com/acme/app"}}))
    works(here, "ctx_a")
    here.w.item(7, "Helper", links=[run("ctx_a")])
    here.w.item(8, "Helper")
    here.w.faults(workers=["ctx_a"])
    assert "7" in here.read(keep=False).unread
    here.w.faults()
    assert here.record("7")["project"] == "DEMO"
    here.w.faults(workers=["ctx_a"])
    assert here.record("7")["project"] == "DEMO", "its repo is remembered"


# --- signs of life (point 4) ---

def test_only_one_sign_of_life_in_twenty_minutes_while_an_agent_goes_on_and_its_last_one_when_it_stops():
    was, sent = None, []
    for minute in range(0, 60, 5):  # it works for 42 minutes and then stops
        at = min(minute, 42) * 60
        ago = minute * 60 - at
        was = sign((minute * 60 - ago // 60 * 60, 60), was, resting=False)
        sent.append(was["sent"] // 60)
    assert sorted(set(sent)) == [0, 20, 40, 42] and sent[-1] == 42
    assert LIFE_EVERY + 2 * 300 < 3600, "the board calls an agent quiet after an hour"


def test_a_stopped_agent_without_an_end_does_not_make_the_item_look_older(here):
    """Orca gives no end for some agents that were stopped. The one that worked last may be such a one."""
    links = [run("ctx_a", "completed", settledAt=1798000000000), run("ctx_b"), pull(1)]
    here.w.item(7, "Helper", links=links)
    works(here, "ctx_b")
    at = here.record("7")["sign_of_life"]["at"]
    here.w.item(7, links=[links[0], run("ctx_b", "stopped"), pull(1)])
    assert here.record("7")["sign_of_life"]["at"] == at == here.record("7/ctx_b")["sign_of_life"]["at"], "the last one it gave"
    here.w.item(8, "Helper", links=[links[0], run("ctx_c", "stopped"), pull(2)])  # nobody saw this one alive
    assert here.record("8")["not_read"] == ["sign_of_life"] and "sign_of_life" not in here.record("8")


def test_the_same_moment_read_later_is_no_change():
    was = sign((10_000, 60), None, resting=False)
    for now in range(10_000 + 7200, 10_000 + 10_800, 300):  # `2h ago` for a whole hour
        was = sign((now - 7200, 3600), was, resting=False)
        assert was["sent"] == 10_000
    assert sign(None, was, resting=False)["sent"] == 10_000, "gone: the last one stays"


def test_a_quiet_half_hour_changes_no_record(here):
    works(here, "ctx_a", seen=time.time() - 600, activity="idle")
    here.w.item(7, "Helper", links=[run("ctx_a"), pull(1)])
    first = here.read().records
    assert first[0]["sign_of_life"]["idle"] and first[1]["sign_of_life"] == {**first[0]["sign_of_life"]}
    for later in (1, 2, 50):
        assert here.read(later=later).records == first


def test_an_agent_that_is_gone_keeps_its_last_sign_and_one_never_seen_says_so(here):
    works(here, "ctx_a")
    here.w.item(7, "Helper", links=[run("ctx_a"), pull(1)])
    at = here.record("7/ctx_a")["sign_of_life"]["at"]
    works(here, "ctx_a", live="gone")
    assert here.record("7/ctx_a")["sign_of_life"]["at"] == at
    here.w.item(8, "Helper", links=[run("ctx_b"), pull(2)])
    works(here, "ctx_b", live="gone")
    assert here.record("8/ctx_b")["not_read"] == ["sign_of_life"] and here.record("8")["not_read"] == ["sign_of_life"]


# --- the rest of a record ---

def test_every_record_has_its_own_time_and_fits_the_contract(here):
    works(here, "ctx_a")
    here.w.change(lambda w: w["automations"].append({"id": "a-1", "enabled": True, "nextRunAt": int((time.time() + 3600) * 1000), "on": [{"source": "github", "event": "pr_merged", "subject": "x#9"}]}))
    here.w.item(7, "Helper", title="[DEMO-E2] Ship it", links=[run("ctx_a", report={"subject": "**Built** it."}), pull(1), {"kind": "url", "ref": "https://github.com/acme/app/issues/3"}],
                chat={"id": "c-7"}, doneMeans="Live.", description="Started by D-10.")
    here.w.item(8, "Second", status="waiting", wait={"text": "Automation 'Look again' runs at 9"}, links=[{"kind": "automation", "ref": "a-1", "active": True}])
    e = here.w.event(9, text="Which? (D-4)", ask={"questions": [{"prompt": "Which? (D-4)", "options": [{"label": "A"}]}]})
    here.w.event(9, actor="owner", text="Which? (D-4) → A", answers=e)
    here.w.event(9, text="Push it?", ask={"questions": [{"prompt": "Push it?", "options": [{"label": "Yes"}, {"label": "No"}]}]}, chat="c-9")
    here.w.item(9, "Second", status="needs_you", question={"text": "Push it?", "decisions": [{"question": "Push it?"}]})
    here.w.item(10, "Second", status="done", closedAt=int(time.time() * 1000))
    records = {r["id"]: r for r in here.read().records}
    for r in records.values():
        m = {"contract": 1, "id": "x", "type": "record.changed", "record": stamped(r, 1)}
        assert not schema.problems("message", m) and not schema.unknown("message", m), r
        assert r["last_activity_at"]
    assert (records["7"]["epic"], records["7"]["title"], records["7"]["project"]) == ("DEMO-E2", "Ship it", "DEMO")
    assert records["7"]["links"] == [{"type": "requested_by", "to": "https://github.com/acme/app/issues/3"}, {"type": "delivered_by", "to": "https://github.com/acme/app/pull/1"},
                                     {"type": "worked_by", "to": "run:ctx_a"}, {"type": "asks", "to": "code:D-10"}]
    assert "chat:c-7" in records["7"]["addresses"]
    assert records["8"]["wait"]["event"] == "merge of #9" and records["8"]["next_step"] == "Look again"
    assert [a["to"] for a in records["9"]["answers"]] == ["code:D-4"] and records["9"]["asked_here"][0]["open"] and records["9"]["waits_on"] == "human:sam"
    assert "waits_on" not in records["10"]


def test_automations_that_cannot_be_read_leave_the_wait_as_it_was(here):
    here.w.item(8, "Second", status="waiting", wait={"text": "For the review"})
    here.w.faults(automations=True)
    r = here.record("8")
    assert r["not_read"] == ["wait"] and "wait" not in r and r["next_step"] == "For the review"


def test_comments_after_a_gap_go_oldest_first_and_are_read_once(here):
    here.w.item(7, "Helper")
    here.read()
    for n in range(23):
        here.w.event(7, text=f"Step {n}.")
    found = here.read(keep=False)
    parts = [[ln["text"] for ln in r["progress"]] for r in (*found.earlier["7"], found.records[0])]
    assert parts[-1] == [f"Step {n}." for n in range(22, 17, -1)]
    first_time = list(dict.fromkeys(t for p in parts for t in reversed(p)))
    assert first_time == [f"Step {n}." for n in range(23)], "each line once, in order, however often it is sent"
    assert here.read().earlier and not here.read().earlier, "a run whose lines did not arrive reads them again; after that they are not"


def test_an_item_whose_history_cannot_be_read_still_goes_and_keeps_its_lines(here):
    here.w.item(7, "Helper")
    here.w.event(7, text="One.")
    here.read()
    here.w.event(7, text="Two.")
    here.w.faults(show=[7])
    found = here.read()
    assert [ln["text"] for ln in found.records[0]["progress"]] == ["One."] and "helper#7 (its comments)" in found.skipped
    here.w.faults()
    assert [ln["text"] for ln in here.record("7")["progress"]] == ["Two.", "One."]
