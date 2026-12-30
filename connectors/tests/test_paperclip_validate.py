"""Ask to validate as one comment, and two companies that never meet (loopboard#111)."""
import json
import re

import pytest

from fake_paperclip import C, C2, POST, POST2, READ, READ2, iid
from loopboard_connectors import paperclip_notes as pn
from loopboard_connectors import paperclip_validate as pv
from test_paperclip_answers import Both, mine
from test_paperclip_notes import BOARD, NOW, World

CRITERIA = ["The size guide opens on a phone.", "Every size has centimetres.", "Check: open it on the live shop."]
SECOND = {"id": C2, "prefix": "WEB", "projects": ["SITE"], "enabled": True, "read_key_env": "R2", "post_key_env": "P2"}


def table(c):
    return "[[paperclip_notes.company]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in c.items())


@pytest.fixture
def w(tmp_path, capsys):
    world = World(tmp_path, capsys)
    world.queue = Both()

    def companies(*tables, top="answers = true\n"):
        world.config.write_text(f'[loopboard]\nurl = "{BOARD}"\ntoken_env = "T"\n[paperclip_notes]\nenabled = true\nurl = "{world.base}"\n'
                                f'issue_url = "https://p.example.test/issues/{{identifier}}"\nread_key_env = "R"\npost_key_env = "P"\n{top}'
                                + "".join(map(table, tables)))
    world.companies = companies
    companies({"id": C, "prefix": "OPS", "projects": ["DEMO"], "enabled": True}, SECOND)
    world.check = lambda ref="OPS-1", project="DEMO", **more: world.queue.add(
        ref, None, kind="validate", task_key=f"{project}-7", project=project, task_criteria=CRITERIA, held_reason=None, **more)
    world.fake.add(1)
    world.fake.add(2, company=C2, prefix="WEB", agent="b1")
    yield world
    world.server.shutdown()
    world.server.server_close()


def last(w):
    return w.queue.acks[-1][1:]


# --- what the agent reads -----------------------------------------------------------------------------------------

def test_the_comment_names_each_outcome_and_the_check(w):
    n = w.check()
    assert w.run()[1]["sent"] == 1
    (body,) = w.posted()
    assert body.startswith("From Loopboard: please validate this work (DEMO-7).")
    for part in ("1. The size guide opens on a phone.", "2. Every size has centimetres.", "The one check at the end:\n- open it on the live shop.",
                 "met, not met or can't tell, with evidence", f"Start your reply with: Validation {n['id']}"):
        assert part in body
    assert w.fake.runs == ["a1"] and w.fake.issues["OPS-1"]["status"] == "in_progress"


def test_a_task_without_done_when_still_asks_for_verdicts():
    said = pv.text({"id": 3, "task_key": "DEMO-1", "task_criteria": []})
    assert "No done-when is written" in said and "Done when:" not in said and "met, not met or can't tell" in said
    assert "Look at this in particular: the phone" in pv.text({"id": 3, "text": "the phone", "task_criteria": ["Check: x"]})


# --- the reply is tied to the request -----------------------------------------------------------------------------

def test_the_answer_goes_to_its_request_and_the_other_comment_to_the_note(w):
    note = w.queue.add("OPS-1", "Use the short copy.", project="DEMO")
    ask = w.check()
    w.run()
    w.fake.say(1, f"**Validation {ask['id']}**\n1. met: opened it on a phone.")
    w.run()
    assert ask["reply"].startswith("**Validation 2**") and ask["state"] == "acted" and note["state"] == "delivered"
    w.fake.say(1, "Short copy is in.")
    w.run()
    assert note["reply"] == "Short copy is in."


def test_talk_before_the_answer_is_not_the_answer(w):
    n = w.check()
    w.run()
    w.fake.say(1, "I met the courier team and start on this now.")
    assert w.run()[1]["replies"] == 0 and n["state"] == "delivered"
    w.fake.say(1, "1. Not met: no centimetres yet.\n2. can't tell")
    w.run()
    assert n["reply"].startswith("1. Not met")


def test_an_answer_to_another_request_is_left_alone(w):
    n = w.check()
    w.run()
    w.fake.say(1, "Validation 99\n1. met: yes.")
    assert w.run()[1]["replies"] == 0
    w.fake.say(1, "1. met: an answer that forgot its number.")
    w.fake.say(1, f"Validation {n['id']}\n1. met: the numbered one.")
    w.run()
    assert "the numbered one" in n["reply"]


@pytest.mark.parametrize("text, yes", [("1. met: a", True), ("**Met**", True), ("| x | not met | y |", True), ("Can\u2019t tell, no access", True),
                                       ("1 - met", True), ("We met yesterday", False), ("The goal is met by the team", False), ("Working on it", False)])
def test_what_reads_as_a_verdict(text, yes):
    assert pv.gives_verdicts(text) is yes


# --- a message changes nothing ------------------------------------------------------------------------------------

def blocked(w, ref): w.fake.issues[ref]["status"] = "blocked"
def retried(w, ref): w.fake.issues[ref]["retry"] = True
def asks(w, ref): w.fake.ask(int(ref[-1]), payload={"version": 1, "prompt": "Merge?", "supersedeOnUserComment": True})
def nobody(w, ref): w.fake.issues[ref]["agent"] = None
def done(w, ref): w.fake.issues[ref]["status"] = "done"
def canceled(w, ref): w.fake.issues[ref]["status"] = "cancelled"


@pytest.mark.parametrize("change, state, why", [(blocked, "not_sent", "issue_blocked"), (retried, "held", "agent_retry"), (asks, "not_sent", "card_waits"),
                                                (nobody, "not_sent", "no_agent"), (done, "not_sent", "issue_done"), (canceled, "not_sent", "issue_canceled")])
@pytest.mark.parametrize("ref, project", [("OPS-1", "DEMO"), ("WEB-2", "SITE")])
def test_a_request_that_would_change_the_issue_is_not_sent(w, change, state, why, ref, project):
    change(w, ref)
    before = json.dumps([w.fake.issues, w.fake.cards], sort_keys=True)
    w.check(ref, project)
    w.run()
    assert last(w) == (state, why) and w.fake.runs == [] and not any(m == "POST" for _, m, _ in w.fake.calls)
    assert json.dumps([w.fake.issues, w.fake.cards], sort_keys=True) == before


def test_a_blocked_issue_with_an_open_blocker_takes_one(w):
    w.fake.issues["OPS-1"].update(status="blocked", blockers=1)
    w.check()
    assert w.run()[1]["sent"] == 1 and w.fake.issues["OPS-1"]["status"] == "blocked"


def test_a_retry_that_ended_lets_the_request_go(w):
    retried(w, "OPS-1")
    w.check()
    assert w.run()[1]["held"] == 1
    w.fake.issues["OPS-1"]["retry"] = False
    assert w.run()[1]["sent"] == 1 and len(w.posted()) == 1


def test_notes_keep_today_s_rule_only_where_the_config_says_so(w):
    w.companies({"id": C, "prefix": "OPS", "projects": ["DEMO"], "enabled": True, "keep_status": False}, SECOND)
    for ref in ("OPS-1", "WEB-2"):
        blocked(w, ref)
    w.queue.add("OPS-1", "Go on.", project="DEMO")
    w.queue.add("WEB-2", "Go on.", project="SITE")
    w.run()
    assert w.queue.acks == [(1, "delivered", None), (2, "not_sent", "issue_blocked")]
    assert [w.fake.issues[r]["status"] for r in ("OPS-1", "WEB-2")] == ["todo", "blocked"]


def test_an_answer_on_a_blocked_issue_waits_for_its_blocker_in_a_new_company(w):
    x = w.fake.ask(2, payload=mine()["payload"], createdByAgentId="b1")
    blocked(w, "WEB-2")
    w.queue.answer(x, ref="WEB-2", project="SITE")
    w.run()
    assert last(w) == ("not_sent", "issue_blocked") and w.fake.presses == []


# --- once ---------------------------------------------------------------------------------------------------------

def test_a_request_is_posted_once_whatever_happens(w):
    n = w.check()
    w.queue.lose = 1
    assert w.run()[0] == 1 and len(w.posted()) == 1  # posted, not reported
    n["task_criteria"] = ["Another outcome."]  # the task was edited meanwhile
    assert w.run()[1]["sent"] == 1 and len(w.posted()) == 1 and w.fake.runs == ["a1"]


def test_two_runs_at_once_with_other_words_post_one(w):
    n = w.check()

    def other_run():
        w.fake.before_post = None
        w.run()
        n["task_criteria"] = []
    w.fake.before_post = other_run
    w.run()
    assert len(w.posted()) == 1 and n["state"] == "delivered" and w.queue.acks == [(1, "delivered", None)] * 2


def test_a_worker_that_does_not_know_the_word_has_none(w):
    w.queue.add("OPS-1", "A note.", project="DEMO")
    old = w.queue.__call__
    w.send = lambda method, url, headers, body=None: (422, None) if "kind=validate" in url else old(method, url, headers, body) \
        if url.startswith(BOARD) else pn.http_send(method, url, headers, body)
    assert w.run()[1]["sent"] == 1


# --- two companies ------------------------------------------------------------------------------------------------

def test_each_company_gets_its_own_with_its_own_key(w):
    for ref, project in (("OPS-1", "DEMO"), ("WEB-2", "SITE")):
        w.check(ref, project)
        w.queue.add(ref, "A note.", project=project)
    assert w.run()[1]["sent"] == 4
    assert len(w.posted(1)) == len(w.posted(2)) == 2 and sorted(w.fake.runs) == ["a1", "a1", "b1", "b1"]
    for key, _, path in w.fake.calls:
        assert (key in (READ2, POST2)) == (C2 in path or iid(2) in path), path


@pytest.mark.parametrize("ref, project", [("WEB-2", "DEMO"), ("OPS-1", "SITE"), ("NEW-3", "DEMO"), ("OPS-1", "OTHER")])
def test_a_message_that_fits_no_company_reaches_none(w, ref, project):
    w.check(ref, project)
    w.queue.add(ref, "A note.", project=project)
    w.run()
    assert [a[1:] for a in w.queue.acks] == [("not_sent", "switched_off")] * 2 and w.fake.calls == []


def test_an_issue_that_carries_the_prefix_in_another_company_is_not_found(w):
    w.fake.issues["OPS-1"]["company"] = C2
    w.check()
    w.run()
    assert last(w) == ("not_sent", "not_on_board") and w.posted() == []


def test_a_company_switched_off_is_never_called(w):
    w.companies({"id": C, "prefix": "OPS", "projects": ["DEMO"], "enabled": True}, {**SECOND, "enabled": False})
    del w.env["R2"], w.env["P2"]  # and needs no keys
    w.check("WEB-2", "SITE")
    w.check()
    x = w.fake.ask(2, payload=mine()["payload"])
    w.queue.answer(x, ref="WEB-2", project="SITE")
    code, out = w.run()
    assert (code, out["sent"], out["not_sent"]) == (0, 1, 2) and not any(C2 in p or iid(2) in p for _, _, p in w.fake.calls)


def test_answers_have_their_own_switch_per_company(w):
    w.companies({"id": C, "prefix": "OPS", "projects": ["DEMO"], "enabled": True}, {**SECOND, "answers": False})
    x = w.fake.ask(2, payload=mine()["payload"])
    w.queue.answer(x, ref="WEB-2", project="SITE")
    w.run()
    assert last(w) == ("not_sent", "switched_off") and w.fake.presses == []


def test_a_refused_login_of_one_company_does_not_stop_the_other(w):
    w.env["P2"] = "wrong"
    w.check("WEB-2", "SITE")
    w.check()
    code, out = w.run()
    assert (code, out["held"], out["sent"], out["stopped"], out["stopped_for"]) == (1, 1, 1, "login_refused", ["WEB"])


@pytest.mark.parametrize("change", [{"id": C}, {"prefix": "OPS"}, {"prefix": "web"}, {"projects": []}, {"projects": ["site"]}, {"enabled": "yes"},
                                    {"post_key_env": ""}, {"colour": "red"}, {"human_users": "u1"}, {"keep_status": 1}])
def test_a_bad_table_stops_before_any_call(w, change):
    w.companies({"id": C, "prefix": "OPS", "projects": ["DEMO"], "enabled": True}, {**SECOND, **change})
    w.check()
    code, out = w.run()
    assert code == 2 and out["error"] and w.fake.calls == [] and w.queue.acks == []


def test_tables_and_the_old_list_do_not_mix(w):
    w.companies(SECOND, top=f'companies = ["{C}"]\n')
    assert w.run()[0] == 2


def test_a_table_is_off_until_it_says_so(w):
    w.companies({k: v for k, v in SECOND.items() if k != "enabled"})
    w.check("WEB-2", "SITE")
    w.run()
    assert last(w) == ("not_sent", "switched_off") and w.fake.calls == []


def test_the_config_of_today_also_validates(w):
    w.write()
    w.check()
    assert w.run()[1]["sent"] == 1
    blocked(w, "OPS-1")
    w.check()
    w.run()
    assert last(w) == ("not_sent", "issue_blocked")


def test_the_example_config_has_a_table_that_loads():
    import tomllib
    from pathlib import Path

    text = (Path(__file__).parents[1] / "config.example.toml").read_text()
    tables = re.sub(r"^# (?=\[\[paperclip_notes\.company|id =|prefix =|projects =|enabled =|answers =|keep_status =|read_key_env =|post_key_env =)", "",
                    text[text.index("# [[paperclip_notes.company]]"):], flags=re.M)
    s = {"read_key_env": "R", "post_key_env": "P", **tomllib.loads(tables)["paperclip_notes"]}
    assert len(pn.company_tables(s)) == 2
