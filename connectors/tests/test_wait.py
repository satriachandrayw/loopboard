"""A scheduled wait (GitHub issue #7, docs/design-waiting-label.md): with `send_wait = true` the Orca connector reads
`automations list --json` once per run and sends each Waiting item's next wake and what can wake it sooner (`wait`),
with its wait note cut to a short line as `next_step`; the Kanban connector sends a scheduled card's
`scheduled_until`. Off, the payloads are byte-for-byte what they were."""
import json

import pytest

from loopboard_connectors import kanban, orca
from loopboard_connectors.contract import SourceError
from test_kanban_events_db import TENANTS, last_line, list_only, make_db, payloads, run_cli_main
from test_orca import ALIASES, REPOS, raw

NOW = 1_800_000_000  # seconds
MS = 1000
H = 3600


def auto(id_, *, by=None, next_run=None, rrule=None, on=None, enabled=True, prompt="secret host 10.0.0.1"):
    a = {"id": id_, "name": f"Check {id_}", "prompt": prompt, "enabled": enabled, "rrule": rrule,
         "nextRunAt": next_run, "once": {"by": by} if by is not None else None}
    if on is not None:
        a["on"] = on
    return a


def gh(event, n=459, repo="acme/app"):
    subject = f"github:1:2:{n}"
    return {"id": f"on-{event}", "subject": subject, "source": "github", "event": event,
            "names": {subject: f"{repo}#{n}"}}


def alink(ref, active=True):
    return {"kind": "automation", "ref": ref, "name": None, "active": active}


def waiting(number=96, links=(), text="VPS unreachable since 09:30 14 Dec: outage (no reboot); re-check every 2 hours"):
    return raw(number=number, status="waiting", wait={"text": text, "at": (NOW - H) * MS},
               links=[{"kind": "pr", "ref": "acme/app#7"}, *links])


def fake(items, automations, calls):
    def run(argv):
        orca.check_argv(argv[1:])
        calls.append(argv[1:])
        if argv[1:3] == ["bot", "item"]:
            return json.dumps({"ok": True, "result": {"items": items, "nextCursor": None}})
        if argv[1:3] == ["automations", "list"]:
            return json.dumps({"ok": True, "result": {"automations": automations, "items": [], "orphanCount": 0,
                                                       "firedWaits": []}})
        raise AssertionError(argv)
    return run


def ocollect(run, wait=True):
    return {i.external_id: i for i in orca.collect(
        run, cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS, aliases=ALIASES, cache=None,
        closed_days=0, now=NOW, git_remote=lambda path: None, wait=wait)}


def iso(s):
    return orca._iso(s * MS)


# --- the short wait note ---

@pytest.mark.parametrize("note,want", [
    ("VPS unreachable since 09:30 14 Dec: outage (no reboot); re-check every 2 hours",
     "VPS unreachable since 09:30 14 Dec: outage (no reboot); re-check every 2 hours"),
    ("Your restart of the gateway (a check every 2 hours switches it on after it), and the read-out on Thu 17 Dec 19:30",
     "Your restart of the gateway (a check every 2 hours switches it on after it), and the read-out on Thu 17 Dec 19:30"),
    ("Automation 'Homepage test one-week check' runs Sun 20 Dec 10:00 WIB", "Homepage test one-week check"),
    ("2-hourly watch 3be014e6-c654-4224-97e6-88589f75459e (next 23:36 WIB)", "2-hourly watch (next 23:36 WIB)"),
    ("Quiet week runs; readout Mon 21 Dec 09:00 WIB", "Quiet week runs; readout Mon 21 Dec 09:00 WIB"),
    # What is finished comes first, what it waits for after it: cut there, it read as done (loopboard#133).
    ("The fix is live; the count of paid orders is ready on Monday.", "The fix is live; the count of paid orders is ready on Monday"),
    ("Built.\n\nWaits for the checks of #41, https://github.com/acme/app/pull/41", "Built. Waits for the checks of #41,"),
    ("The one-week trial readout. The automation wakes me on 16 Dec 16:00 WIB.", "The one-week trial readout. The automation wakes me on 16 Dec 16:00 WIB"),
])
def test_wait_what(note, want):
    assert orca.wait_what(note) == want


def test_wait_what_is_at_most_200_on_a_word():
    assert orca.wait_what("word " * 40) == ("word " * 40).strip()  # 199 characters: whole
    out = orca.wait_what("word " * 41)
    assert len(out) <= 200 and out.endswith("word…")
    assert orca.wait_what("") is None and orca.wait_what(None) is None and orca.wait_what(" ; ") is None


# --- Orca: the wake ---

def test_nearest_future_wake_and_no_prompt():
    items = [waiting(links=[alink("a-far"), alink("a-near"), alink("a-old", active=False), alink("a-off")])]
    autos = [auto("a-far", by=(NOW + 30 * H) * MS), auto("a-near", by=(NOW + H) * MS, on=[gh("pr_closed"), gh("ci_finished")]),
             auto("a-old", by=(NOW + 10) * MS), auto("a-off", by=(NOW + 60) * MS, enabled=False)]
    calls = []
    p = ocollect(fake(items, autos, calls))["helper#96"].to_payload()
    assert p["wait"] == {"until": iso(NOW + H), "event": "checks of #459"}
    assert p["next_step"] == "VPS unreachable since 09:30 14 Dec: outage (no reboot); re-check every 2 hours"
    assert "secret" not in json.dumps(p) and "Check a-" not in json.dumps(p)
    assert [c for c in calls if c[0] == "automations"] == [["automations", "list", "--json"]]


def test_repeating_automation_uses_next_run():
    items = [waiting(links=[alink("daily")])]
    p = ocollect(fake(items, [auto("daily", next_run=(NOW + 9 * H) * MS, rrule="0 8 * * *")], []))["helper#96"]
    assert p.to_payload()["wait"] == {"until": iso(NOW + 9 * H), "event": None}


def test_only_past_wakes_send_the_newest_so_it_can_read_overdue():
    items = [waiting(links=[alink("p1"), alink("p2")])]
    autos = [auto("p1", by=(NOW - 5 * H) * MS), auto("p2", by=(NOW - 3 * H) * MS)]
    assert ocollect(fake(items, autos, []))["helper#96"].to_payload()["wait"] == {"until": iso(NOW - 3 * H), "event": None}


def test_nothing_booked_is_an_empty_wait():
    items = [waiting(links=[alink("gone", active=False)]), waiting(number=97, links=[alink("missing")])]
    got = ocollect(fake(items, [], []))
    assert got["helper#96"].to_payload()["wait"] == {"until": None, "event": None}
    assert got["helper#97"].to_payload()["wait"] == {"until": None, "event": None}


@pytest.mark.parametrize("on,want", [
    ([gh("review")], "review of #459"), ([gh("review_comment")], "review of #459"), ([gh("pr_merged")], "merge of #459"),
    ([gh("comment")], "a comment on #459"), ([gh("pr_closed"), gh("pr_conflicted")], "a change to #459"),
    ([{"id": "x", "source": "slack", "event": "message"}], "a slack message"),
    ([gh("ci_finished"), gh("review"), gh("pr_merged")], "checks of #459"),
])
def test_event_phrases(on, want):
    items = [waiting(links=[alink("ev")])]
    p = ocollect(fake(items, [auto("ev", by=(NOW + H) * MS, on=on)], []))["helper#96"].to_payload()
    assert p["wait"]["event"] == want


def test_every_waiting_item_gets_a_wait_with_or_without_a_project():
    items = [raw(number=1, status="in_progress", links=[{"kind": "pr", "ref": "acme/app#7"}, alink("a")]),
             raw(number=2, status="waiting", wait={"text": "Filed by hand."}, links=[alink("a")]),  # no project
             waiting(number=3, links=[alink("a")])]
    got = ocollect(fake(items, [auto("a", by=(NOW + H) * MS)], []))
    assert "wait" not in got["helper#1"].to_payload()
    assert got["helper#2"].project_key is None
    assert got["helper#2"].to_payload()["wait"]["until"] == iso(NOW + H)
    assert got["helper#2"].to_payload()["next_step"] == "Filed by hand"
    assert got["helper#3"].to_payload()["wait"]["until"] == iso(NOW + H)


def test_off_is_byte_for_byte_and_reads_no_automations():
    items = [waiting(links=[alink("a")])]
    calls = []
    off = ocollect(fake(items, [auto("a", by=(NOW + H) * MS)], calls), wait=False)
    assert not [c for c in calls if c[0] == "automations"]
    before = orca.collect(fake(items, [], []), cli="orca", bot="Helper", prefix="helper", human="owner", repos=REPOS,
                          aliases=ALIASES, cache=None, closed_days=0, now=NOW, git_remote=lambda path: None)
    assert [json.dumps(i.to_payload()) for i in off.values()] == [json.dumps(i.to_payload()) for i in before]
    assert off["helper#96"].to_payload()["next_step"].startswith("VPS unreachable since 09:30 14 Dec: outage (no reboot)")


def test_no_automations_read_without_a_waiting_item():
    calls = []
    ocollect(fake([raw(number=1, status="in_progress", links=[{"kind": "pr", "ref": "acme/app#7"}])], [], calls))
    assert not [c for c in calls if c[0] == "automations"]


def test_bad_automations_shape_fails_the_leg():
    def run(argv):
        if argv[1:3] == ["automations", "list"]:
            return json.dumps({"ok": True, "result": {"automations": "nope"}})
        return json.dumps({"ok": True, "result": {"items": [waiting(links=[alink("a")])], "nextCursor": None}})
    with pytest.raises(SourceError, match="unexpected automations shape"):
        ocollect(run)


def test_allowlist_takes_the_automations_read_and_nothing_near_it():
    orca.check_argv(["automations", "list", "--json"])
    for bad in (["automations", "list"], ["automations", "show", "x", "--json"], ["automations", "list", "--json", "--x"],
                ["automations", "run", "--json"]):
        with pytest.raises(SourceError):
            orca.check_argv(bad)


# --- Kanban ---

def kcollect(db, lst, wait=True):
    return {i.external_id: i for i in kanban.collect(list_only(lst), human="owner", tenants=TENANTS, board=None,
                                                     events_db=str(db), send_wait=wait)}


def card(id_, status, **over):
    return {"id": id_, "title": f"Card {id_}", "status": status, "assignee": "maker", "tenant": next(iter(TENANTS)),
            "created_at": NOW - 10 * H, "started_at": None, "completed_at": None, "body": None, **over}


def test_kanban_scheduled_card_sends_its_wake(tmp_path):
    db = make_db(tmp_path / "k.db", [])
    lst = [card("1", "scheduled", scheduled_until=NOW + 5 * H), card("2", "scheduled", scheduled_until=None),
           card("3", "running", scheduled_until=NOW + H)]
    got = kcollect(db, lst)
    assert got["1"].to_payload()["wait"] == {"until": kanban._iso(NOW + 5 * H), "event": None}
    assert got["2"].to_payload()["wait"] == {"until": None, "event": None}
    assert "wait" not in got["3"].to_payload()
    off = kcollect(db, lst, wait=False)
    assert payloads(off.values()) == payloads(kanban.collect(list_only(lst), human="owner", tenants=TENANTS, board=None,
                                                             events_db=str(db)))
    assert all("wait" not in p for p in payloads(off.values()))


def test_cli_kanban_send_wait_switch(tmp_path, capsys):
    db = make_db(tmp_path / "k.db", [])
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", "--events-db", str(db), cfg_extra='send_wait = "yes"\n')
    assert code == 2 and last_line(out)["error"] == "[kanban] send_wait must be true or false"
    code, out = run_cli_main(tmp_path, capsys, "--dry-run", "--events-db", str(db), cfg_extra="send_wait = true\n")
    assert code == 0 and "waits" in last_line(out)
