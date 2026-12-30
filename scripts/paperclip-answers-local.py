#!/usr/bin/env python3
"""Answers to question cards end to end, on this machine only (loopboard#73): a local Worker with a fresh D1, the real
delivery script as its own process, and a fake Paperclip with two companies, the second one switched off. Prints
`ANSWERS PASS` when every check holds.

    python3 scripts/paperclip-answers-local.py [--port 8813] [--keep DIR]

Options as in scripts/paperclip-notes-local.py, whose Worker and fake it uses. --keep leaves one task per state."""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "connectors" / "src")]
spec = importlib.util.spec_from_file_location("notes_local", ROOT / "scripts" / "paperclip-notes-local.py")
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)
from loopboard_connectors import paperclip_cards as cards  # noqa: E402

SITE = 31  # the one issue of the second company
check, POST, READ, UV, URL = notes.check, notes.POST, notes.READ, notes.UV, notes.URL
LENGTH = {"version": 1, "title": "How long should the price test run?", "questions": [
    {"id": "q1", "prompt": "How long should the price test run?", "selectionMode": "single", "required": True,
     "options": [{"id": "a", "label": "Until 20 January", "description": "Six weeks, enough orders to be sure."},
                 {"id": "b", "label": "Until New Year", "description": "Three weeks. The holiday may skew it."}]},
    {"id": "q2", "prompt": "Which pages should it cover?", "selectionMode": "multi",
     "options": [{"id": "x", "label": "Product page"}, {"id": "y", "label": "Cart"}, {"id": "z", "label": "Checkout"}]}]}
BANNERS = {"version": 1, "prompt": "Which old banners may go?", "acceptLabel": "Remove the ticked ones", "rejectLabel": "Keep them all",
           "options": [{"id": "a", "label": "Spring sale"}, {"id": "b", "label": "Free shipping week"}, {"id": "c", "label": "Store opening"}], "minSelected": 1}
MERGED = {"version": 1, "prompt": "The upload fix is ready and its checks are green. The release waits for this merge.",
          "acceptLabel": "Yes, merged", "rejectLabel": "Not yet", "rejectReasonLabel": "What should change first?"}
LOYALTY = ("What is in it:\n\n- a page that shows the points and what they buy\n- a line in the account menu\n\n"
           "The checks are green and QA tried it on a phone. It goes live with Friday's release if it is merged by then.")
# number: (the task, the card's title, its payload, its kind)
TASKS = {1: ("Fix the upload page", "Did you merge PR #7?", MERGED, "request_confirmation"),
         2: ("Run the price test", None, LENGTH, "ask_user_questions"),
         3: ("Clean up the banners", "Which old banners may go?", BANNERS, "request_checkbox_confirmation"),
         4: ("Move the help page", "Did you merge PR #9?", MERGED, "request_confirmation"),
         5: ("Speed up the photo page", "Did you merge PR #12?", MERGED, "request_confirmation"),
         6: ("Sort the delivery areas", "May I use the new area names?", {**MERGED, "prompt": "I renamed two areas so they match the courier's list.",
                                                                         "acceptLabel": "Use them", "rejectLabel": "Keep the old names"}, "request_confirmation"),
         7: ("Rewrite the refund mail", "Is the new refund text right?", {**MERGED, "prompt": "It now says refunds take three working days.",
                                                                         "acceptLabel": "It is right", "rejectLabel": "Change it"}, "request_confirmation"),
         8: ("Tidy the tag list", "Did you merge PR #15?", MERGED, "request_confirmation"),
         9: ("Merge the price tables", "Did you merge PR #16?", MERGED, "request_confirmation"),
         10: ("Update the opening hours", "Did you merge PR #17?", MERGED, "request_confirmation"),
         11: ("Retire the old coupon", "Did you merge PR #18?", MERGED, "request_confirmation"),
         12: ("Translate the size guide", "Did you merge PR #19?", MERGED, "request_confirmation"),
         13: ("Give the shop a new key", "Allow the shop key?", {**MERGED, "secretProposal": {"version": 1}}, "request_confirmation"),
         14: ("Add the loyalty points page", "Did you merge PR #21?", {**MERGED, "detailsMarkdown": LOYALTY}, "request_confirmation"),  # these two stay open
         15: ("Test the new prices", None, LENGTH, "ask_user_questions"),
         16: ("Shorten the footer", "Did you merge PR #22?", MERGED, "request_confirmation")}


def run_checks(stack, fake, paper, where):
    call = stack.call
    call("POST", "/api/projects", {"key": "DEMO", "name": "Demo shop"})
    epic = call("POST", "/api/projects/DEMO/epics", {"title": "Shop clean-up", "stage": "build", "waiting_on": "agent:builder",
                                                     "goal": "A shop that is quick and easy to read.", "manual_column": "todo"})[1]["key"]
    card = {}
    for n, (_, title, payload, kind) in TASKS.items():
        fake.add(n)
        card[n] = fake.ask(n, n, payload=payload, kind=kind, title=title)

    def sync(age=900):
        """What the sync sends for the issues as Paperclip has them now, cards through the connector's own code."""
        now, items = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age)), []
        for n, (title, *_) in TASKS.items():
            url, i = URL.replace("{identifier}", f"OPS-{n}"), fake.issues[f"OPS-{n}"]
            pending, settled = cards.of_issue(json.loads(json.dumps(fake.cards[i["id"]])), url=url, known=[card[n]["id"]], human="owner", users=["u1"],
                                              names={"a1": "Builder"}, answers=True)
            items.append({"external_id": f"OPS-{n}", "title": title, "status_category": "done" if i["status"] == "done" else "in_progress",
                          "raw_status": i["status"], "epic_key": epic, "owner": "agent:builder", "waiting_on": "agent:builder", "url": url,
                          "last_activity_at": now, "cards": pending, "settled_cards": settled})
        status, out = call("POST", "/api/ingest", {"source": "paperclip", "items": items}, "paper")
        assert status == 200, out
    sync()
    key = {t["summary"]: t["key"] for lane in call("GET", "/api/projects/DEMO/tasks")[1]["lanes"] for col in lane["tasks"].values() for t in col}
    key = {n: key[TASKS[n][0]] for n in TASKS}
    code = {n: f"pc:{card[n]['id'][:8]}" for n in TASKS}
    config = where / "notes.toml"
    base = (f'[loopboard]\nurl = "{stack.base}"\ntoken_env = "T"\n[paperclip_notes]\nenabled = true\nurl = "{paper}"\n'
            f'read_key_env = "R"\npost_key_env = "P"\nissue_url = "{URL}"\nhuman_users = ["u1"]\n')
    config.write_text(base + notes.tables(second=False))
    # The second company's own question, in its own project.
    x = notes.Fake.ask(fake, SITE, SITE, payload=MERGED, title="Did you merge PR #31?", createdByAgentId="b1")
    url = URL.replace("{identifier}", f"WEB-{SITE}")
    notes.site_task(call, fake, SITE, "Rewrite the about page", cards=cards.of_issue([json.loads(json.dumps(x))], url=url, known=[], human="owner", users=["u1"],
                                                                                     names={"b1": "Writer"}, answers=True)[0])
    card[SITE], code[SITE] = x, f"pc:{x['id'][:8]}"

    def script(hook=None):
        proc = subprocess.Popen([*UV, "python", "-m", "loopboard_connectors.paperclip_notes", "--config", str(config)], cwd=ROOT / "connectors",
                                env={**stack.env, "T": stack.tokens["notes"], **notes.KEYS}, stdout=subprocess.PIPE, text=True,
                                start_new_session=True)
        if hook:
            hook(proc)
        out = proc.communicate(timeout=120)[0]
        return json.loads(out) if out.strip() else None

    def one(n):
        return call("GET", f"/api/decisions/{code[n]}")[1]

    def answer(n, **body):
        status, out = call("POST", f"/api/decisions/{code[n]}/card-answer", {"expected_seq": one(n)["seq"], **({"action": "accept"} | body)})
        assert status == 200, out
        return out

    def newest(n):
        return call("GET", f"/api/tasks/{key[n]}/messages")[1]["messages"][0]

    def pressed(n):
        return [(a, b) for i, a, b in fake.presses if i == card[n]["id"]]

    def needs():
        return {r["reply_code"] for r in call("GET", "/api/needs-you")[1]}
    check("every card is in Needs you, each with its own labels", needs() == set(code.values()) and one(1)["card_form"]["accept"] == "Yes, merged", one(1))
    check("a card that gives access takes no answer here", "card_form" not in one(13)
          and call("POST", f"/api/decisions/{code[13]}/card-answer", {"action": "accept", "expected_seq": one(13)["seq"]})[0] == 409, one(13))

    # the script's own switch
    answer(1)
    check("a queued answer takes its question out of Needs you", newest(1)["state"] == "queued" and code[1] not in needs(), newest(1))
    out = script()
    check("with its switch off the script does not touch answers", "answers" not in out and newest(1)["state"] == "queued" and not fake.presses, out)
    config.write_text(base + "answers = true\n" + notes.tables(second=False))
    answer(SITE)
    script()
    check("a company switched off gets no answer, and its question is back", pressed(SITE) == [] and not notes.touched(fake, SITE)
          and one(SITE)["card_form"]["not_sent"]["reason"] == "switched_off" and code[SITE] in needs(), one(SITE))

    # each kind, once
    answer(2, action="respond", answers=[{"question": "q1", "options": ["a"]}, {"question": "q2", "options": ["x", "z"], "text": "The basket mail"}])
    answer(3, options=["a", "c"])
    answer(4, action="reject", reason="Wait for the last check")
    script()
    check("yes presses the card's own yes", pressed(1) == [("accept", {})] and newest(1)["state"] == "delivered", newest(1))
    check("a question card gets an answer to each question", pressed(2) == [("respond", {"answers": [
        {"questionId": "q1", "optionIds": ["a"]}, {"questionId": "q2", "optionIds": ["x", "z"], "otherText": "The basket mail"}]})], pressed(2))
    check("a tick list sends what he ticked", pressed(3) == [("accept", {"selectedOptionIds": ["a", "c"]})], pressed(3))
    check("no carries his reason", pressed(4) == [("reject", {"reason": "Wait for the last check"})], pressed(4))
    check("the card is closed on both sides", card[1]["status"] == "accepted" and one(1)["status"] == "done", one(1))
    # on a card of its own, so the repeat shows on no other task
    runs = len(fake.runs)
    stack.sql("update runner_messages set delivered_at = null, link = null, source_ref = null, held_reason = 'unsure' "
              f"where id = {newest(4)['id']}")
    script()
    check("the same answer delivered again presses nothing", len(pressed(4)) == 1 and newest(4)["state"] == "delivered" and len(fake.runs) == runs, newest(4))
    fake.say(1, "Thanks. The fix is out, and large photos upload again.")
    script()
    check("the agent's first comment is the reply", (newest(1)["state"], newest(1)["reply_by"]) == ("acted", "Builder"), newest(1))

    # killed after the press, before the report
    answer(5)

    def kill(proc):
        fake.after_post = lambda: os.killpg(proc.pid, signal.SIGKILL)
    script(kill)
    fake.after_post = None
    check("killed after the press: the answer still reads Queued", newest(5)["state"] == "queued" and len(pressed(5)) == 1, newest(5))
    script()
    check("the next run reports it and presses nothing", newest(5)["state"] == "delivered" and len(pressed(5)) == 1, newest(5))

    # answered in Paperclip first
    answer(6)
    fake.settle(card[6], "reject", {"reason": "The courier asked for them"})
    script()
    check("answered in Paperclip first: nothing is sent and that answer counts", newest(6)["not_sent_reason"] == "card_answered" and pressed(6) == []
          and (one(6)["status"], one(6)["answer"]) == ("done", "Keep the old names: The courier asked for them") and code[6] not in needs(), one(6))

    # not sent, and the question is back
    def not_sent(n, why, before, back=True):
        answer(n)
        before()
        script()
        check(f"not sent: {why}", newest(n)["not_sent_reason"] == why and pressed(n) == [] and (code[n] in needs()) == back, newest(n))
    fake.agents["a2"] = ("Builder", "paused")
    not_sent(7, "agent_paused", lambda: fake.issues["OPS-7"].update(agent="a2"))
    check("the question says why it is back", one(7)["card_form"]["not_sent"]["reason"] == "agent_paused", one(7))
    not_sent(8, "issue_done", lambda: fake.issues["OPS-8"].update(status="done"), back=False)
    not_sent(9, "card_changed", lambda: card[9].update(title="Did you merge PR #16 and #17?"))
    check("no buttons until the new question is here", "card_form" not in one(9), one(9))
    not_sent(10, "too_old", lambda: stack.sql("update runner_messages set created_at = created_at - 90000 where target = 'paperclip:OPS-10'"))
    not_sent(11, "card_gone", lambda: card[11].update(status="cancelled"), back=False)

    # the sync comes by again: what it reads agrees, and nothing answered comes back
    sync(age=0)
    check("the next sync brings nothing back", needs() == {code[n] for n in (7, 9, 10, 12, 13, 14, 15, 16, SITE)}, needs())
    check("and the changed question, with its buttons", one(9)["question"] == "Did you merge PR #16 and #17?" and "card_form" in one(9), one(9))
    check("only the listed calls were made", {(k, m) for k, m, _ in fake.calls} == {(READ, "GET"), (POST, "POST")})

    # for a look at it: one that waits, one queued
    fake.down = True
    answer(16)
    script()
    check("Paperclip down: it stays queued and says so", newest(16)["held_reason"] == "paperclip_down", newest(16))
    answer(12)
    (where / "tasks.json").write_text(json.dumps(key))


if __name__ == "__main__":
    if "--port" not in " ".join(sys.argv):
        sys.argv += ["--port", "8813"]
    sys.exit(notes.main(run_checks, ("PAPERCLIP_ANSWERS:DEMO,SITE", "DECISIONS_ANSWER_ENABLED:true"), "ANSWERS"))
