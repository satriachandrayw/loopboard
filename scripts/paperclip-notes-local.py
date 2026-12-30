#!/usr/bin/env python3
"""Notes to Paperclip end to end, on this machine only: a local Worker with a fresh D1, the real delivery script as its
own process, and a fake Paperclip (connectors/tests/fake_paperclip.py) with two companies, the second one switched off until
the end. Prints `NOTES PASS` when every check holds.

    python3 scripts/paperclip-notes-local.py [--port 8812] [--keep DIR]

Needs the built web app only for looking at it. --keep leaves the Worker running with one task per state, its state and
the read token (ui.tok) in DIR, and prints the process group to stop."""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "connectors" / "tests")]
from fake_paperclip import C, C2, POST, POST2, READ, READ2, Fake, iid, start  # noqa: E402

UV = ["uv", "run", "-q", "--python", "3.13"]
failed = []


def check(label, ok, seen=""):
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else f": {seen}"))
    if not ok:
        failed.append(label)


class Stack:
    def __init__(self, where: Path, port: int, more=()):
        self.where, self.base, self.tokens = where, f"http://localhost:{port}", {}
        self.env = {**os.environ, "WRANGLER_SEND_METRICS": "false"}
        self.sh(["npx", "--yes", "wrangler", "d1", "migrations", "apply", "loopboard", "--local", "--persist-to", str(where / "d1")])
        for name, scopes, source in (("ui", "read,write,human", None), ("paper", "ingest", "paperclip"),
                                     ("notes", "runner:paperclip", None), ("orca", "runner:orca", None)):
            out = self.sh([*UV, "python", "scripts/make_token.py", "--name", name, "--scopes", scopes,
                           *(["--source", source] if source else [])])
            self.tokens[name] = next(x[6:] for x in out.splitlines() if x.startswith("TOKEN="))
            self.sql(next(x for x in out.splitlines() if x.startswith("INSERT")))
        (where / "ui.tok").write_text(self.tokens["ui"])
        self.dev = subprocess.Popen(
            [*UV, "pywrangler", "dev", "--port", str(port), "--persist-to", str(where / "d1"), "--var", "NUDGE_ENABLED:true",
             "--var", "PAPERCLIP_NOTES:DEMO,SITE", "--var", 'BUMP_AGENTS:{"builder": "paperclip"}',
             *(x for v in more for x in ("--var", v))],
            cwd=ROOT / "worker", env=self.env, stdout=open(where / "dev.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(90):
            try:
                self.call("GET", "/api/health")
                return
            except OSError:
                time.sleep(2)
        raise SystemExit(f"the Worker did not start, see {where / 'dev.log'}")

    def sh(self, cmd):
        r = subprocess.run(cmd, cwd=ROOT / "worker", env=self.env, capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"{cmd[:6]} failed:\n{r.stdout[-1500:]}{r.stderr[-1500:]}")
        return r.stdout

    def sql(self, text):
        return self.sh(["npx", "--yes", "wrangler", "d1", "execute", "loopboard", "--local", "--persist-to", str(self.where / "d1"),
                        "--command", text])

    def call(self, method, path, body=None, who="ui"):
        """(status, JSON)"""
        req = urllib.request.Request(self.base + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {self.tokens[who]}", "Content-Type": "application/json", "User-Agent": "loopboard-notes-local"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def stop(self):
        try:
            os.killpg(self.dev.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def main(checks=None, more=(), word="NOTES"):
    checks = checks or run_checks
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8812)
    p.add_argument("--keep", type=Path)
    args = p.parse_args()
    where = args.keep or Path(tempfile.mkdtemp(prefix="lb-notes-"))
    where.mkdir(parents=True, exist_ok=True)
    fake = Fake(time.time)
    server, paper = start(fake)
    stack = Stack(where, args.port, more)
    try:
        checks(stack, fake, paper, where)
    except BaseException:
        failed.append("stopped early")
        raise
    finally:
        server.shutdown()
        if args.keep and not failed:
            print(f"Worker left on {stack.base}; stop it with: kill -9 -- -{stack.dev.pid}")
        else:
            stack.stop()
        if not args.keep:
            shutil.rmtree(where, ignore_errors=True)
    print(f"{word} PASS" if not failed else f"{word} FAIL ({len(failed)})")
    return bool(failed)


# number: (title, how the issue is when the sync reads it)
TASKS = {1: ("Shorten the checkout copy", "in_progress"), 2: ("Add the size guide", "in_progress"), 3: ("Fix the empty cart page", "in_progress"),
         4: ("Speed up the photo page", "in_progress"), 5: ("Rewrite the refund mail", "in_progress"), 6: ("Tidy the old banners", "done"),
         7: ("Sort the delivery areas", "in_progress"), 8: ("Clean up the tag list", "in_progress"), 9: ("Merge the price tables", "in_progress"),
         10: ("Update the help page", "in_progress"), 11: ("Retire the old coupon", "in_progress"), 12: ("Check the opening hours", "in_progress"),
         13: ("Translate the size guide", "in_progress"), 14: ("Show the size guide on a phone", "in_progress"),
         15: ("Compress the product photos", "in_progress"), 16: ("Fix the search filter", "blocked"), 17: ("Move the shop to the new server", "blocked"),
         18: ("Rename the colour filter", "in_progress"), 19: ("Add a gift note to the cart", "in_progress")}
DONE_WHEN = "- The size guide opens on a phone without sideways scrolling.\n- Every size shows centimetres.\nCheck: open the guide on a phone in the live shop."
SITE = 31  # the one issue of the second company
URL = "https://paperclip.example.test/issues/{identifier}"


def tables(second: bool, first="", other="") -> str:
    """The two companies of the delivery config: OPS works on DEMO, WEB on SITE with keys of its own."""
    return (f'[[paperclip_notes.company]]\nid = "{C}"\nprefix = "OPS"\nprojects = ["DEMO"]\nenabled = true\n{first}'
            f'[[paperclip_notes.company]]\nid = "{C2}"\nprefix = "WEB"\nprojects = ["SITE"]\nenabled = {str(second).lower()}\n'
            f'read_key_env = "R2"\npost_key_env = "P2"\n{other}')


KEYS = {"R": READ, "P": POST, "R2": READ2, "P2": POST2}


def touched(fake, n) -> bool:
    """Whether a call reached the second company at all."""
    return any(C2 in path or iid(n) in path or key in (READ2, POST2) for key, _, path in fake.calls)


def site_task(call, fake, n, title, **item) -> str:
    """The second company's issue as a task of its own project."""
    call("POST", "/api/projects", {"key": "SITE", "name": "Demo site"})
    epic = call("POST", "/api/projects/SITE/epics", {"title": "Site texts", "stage": "build", "waiting_on": "agent:writer", "goal": "Texts that are right.",
                                                     "manual_column": "todo"})[1]["key"]
    fake.add(n, company=C2, prefix="WEB", agent="b1")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 900))
    status, out = call("POST", "/api/ingest", {"source": "paperclip", "items": [{
        "external_id": f"WEB-{n}", "title": title, "status_category": "in_progress", "raw_status": "in_progress", "epic_key": epic, "owner": "agent:writer",
        "waiting_on": "agent:writer", "url": URL.replace("{identifier}", f"WEB-{n}"), "last_activity_at": now, **item}]}, "paper")
    assert status == 200, out
    return next(t["key"] for lane in call("GET", "/api/projects/SITE/tasks")[1]["lanes"] for col in lane["tasks"].values() for t in col)


def run_checks(stack, fake, paper, where):
    call = stack.call
    call("POST", "/api/projects", {"key": "DEMO", "name": "Demo shop"})
    epic = call("POST", "/api/projects/DEMO/epics", {"title": "Shop clean-up", "stage": "build", "waiting_on": "agent:builder", "goal": "A shop that is quick and easy to read.",
                                                     "manual_column": "todo"})[1]["key"]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 900))

    def sync(ns):
        items = []
        for n in ns:
            title, cat = TASKS[n]
            items.append({"external_id": f"OPS-{n}", "title": title, "status_category": cat, "raw_status": cat, "epic_key": epic,
                          **({"body": f"## Done when\n{DONE_WHEN}"} if n >= 14 else {}),
                          "owner": "agent:builder" if n != 13 else None, "waiting_on": "agent:builder" if cat != "done" else None,
                          "url": URL.replace("{identifier}", f"OPS-{n}"), "last_activity_at": now})
        status, out = call("POST", "/api/ingest", {"source": "paperclip", "items": items}, "paper")
        assert status == 200, out
    for n, (_, cat) in TASKS.items():
        fake.add(n, status=cat, agent="a1" if n != 13 else None)
    fake.issues["OPS-17"]["blockers"] = 1
    sync(TASKS)
    lanes = call("GET", "/api/projects/DEMO/tasks")[1]["lanes"]
    by_title = {t["summary"]: t["key"] for lane in lanes for col in lane["tasks"].values() for t in col}
    key = {n: by_title[title] for n, (title, _) in TASKS.items()}
    config = where / "notes.toml"
    base = (f'[loopboard]\nurl = "{stack.base}"\ntoken_env = "T"\n[paperclip_notes]\nenabled = true\nurl = "{paper}"\n'
            f'read_key_env = "R"\npost_key_env = "P"\nissue_url = "{URL}"\n')
    config.write_text(base + tables(second=False))
    site = site_task(call, fake, SITE, "Rewrite the about page")

    def script(hook=None):
        proc = subprocess.Popen([*UV, "python", "-m", "loopboard_connectors.paperclip_notes", "--config", str(config)], cwd=ROOT / "connectors",
                                env={**stack.env, "T": stack.tokens["notes"], **KEYS}, stdout=subprocess.PIPE, text=True,
                                start_new_session=True)
        if hook:
            hook(proc)
        out = proc.communicate(timeout=120)[0]
        return json.loads(out) if out.strip() else None

    def send(n, text):
        return call("POST", f"/api/tasks/{key[n]}/messages", {"kind": "comment", "text": text})

    def newest(n):
        return call("GET", f"/api/tasks/{key.get(n, site)}/messages")[1]["messages"][0]

    def validate(n):
        return call("POST", f"/api/tasks/{key.get(n, site)}/messages", {"kind": "validate"})

    def posted(n):
        return [c["body"] for c in fake.comments.get(iid(n), []) if c["clientRequestId"]]

    # sent once, then the reply
    status, m = send(4, "Please keep the first photo sharp. The rest can load later.")
    check("a note is queued", (status, m["state"], m["runner"]) == (201, "queued", "paperclip"), m)
    check("the Orca queue does not see it", call("GET", "/api/runners/orca/messages", who="orca")[1] == {"messages": []})
    script()
    m = newest(4)
    check("it is one comment that starts with From Loopboard:", posted(4) == ["From Loopboard: Please keep the first photo sharp. The rest can load later."], posted(4))
    check("the task shows Sent with a link", m["state"] == "delivered" and "#comment-" in (m["link"] or ""), m)
    link, runs = m["link"], len(fake.runs)
    stack.sql(f"update runner_messages set delivered_at = null, link = null, source_ref = null where id = {m['id']}")
    script()
    check("the same note delivered again posts nothing", len(posted(4)) == 1 and newest(4)["link"] == link and len(fake.runs) == runs, posted(4))
    fake.say(4, "Done. The first photo loads sharp in 0.4 s and the rest follow as you scroll.\n\nI also cut the page from 3.1 MB to 900 KB.")
    script()
    m = newest(4)
    check("the agent's first comment is the reply", (m["state"], m["reply_by"]) == ("acted", "Builder") and m["reply"].startswith("Done."), m)
    page = call("GET", f"/api/tasks/{key[4]}?activity_limit=20")[1]
    kinds = [r["kind"] for r in page["activity"] if str(r.get("kind")).startswith("task.message_")]
    check("the activity has each step", kinds[0] == "task.message_acted" and kinds[-1] == "task.message_queued", kinds)

    # killed after the post, before the report
    send(3, "Show three products people often buy.")

    def kill(proc):
        fake.after_post = lambda: os.killpg(proc.pid, signal.SIGKILL)
    script(kill)
    fake.after_post = None
    check("killed after posting: the note still reads Queued", newest(3)["state"] == "queued" and len(posted(3)) == 1, posted(3))
    script()
    check("the next run reports it and posts nothing", newest(3)["state"] == "delivered" and len(posted(3)) == 1, newest(3))

    # Ask to validate: one comment, one at a time, and the answer on its own request
    send(14, "Use centimetres first.")
    status, m = validate(14)
    check("an Ask to validate is queued", (status, m["state"], m["kind"], m["runner"]) == (201, "queued", "validate", "paperclip"), m)
    check("a second tap while one waits sends nothing", validate(14) == (409, {"detail": "validate_waits"}))
    script()
    ask = next((b for b in posted(14) if "Validation" in b), "")
    check("it is one comment with each outcome, the check and what to answer", len(posted(14)) == 2 and all(x in ask for x in (
        "1. The size guide opens on a phone without sideways scrolling.", "2. Every size shows centimetres.", "The one check at the end:\n- open the guide on a phone",
        "met, not met or can't tell, with evidence", f"Validation {m['id']}")), posted(14))
    check("a second tap while the agent works on it sends nothing", validate(14)[0] == 409 and len(posted(14)) == 2)
    fake.say(14, f"**Validation {m['id']}**\n\n1. met: opened it on a 390 px phone, no sideways scrolling.\n2. not met: XL and XXL still show inches only.\n"
                 "3. can't tell: the live shop asks me for a login.")
    script()
    both = {x["kind"]: x for x in call("GET", f"/api/tasks/{key[14]}/messages")[1]["messages"]}
    check("the answer is on the request, not on the note beside it", both["validate"]["state"] == "acted" and "2. not met" in both["validate"]["reply"]
          and both["comment"]["state"] == "delivered", both)
    check("the issue's status, agent and questions are as they were", (fake.issues["OPS-14"]["status"], fake.issues["OPS-14"]["agent"]) == ("in_progress", "a1"))
    check("it started the agent once", fake.runs.count("a1") == 4, fake.runs)
    for n in (16, 17):
        validate(n)
    script()
    check("a blocked issue that nothing blocks any more gets none", newest(16)["not_sent_reason"] == "issue_blocked" and posted(16) == []
          and fake.issues["OPS-16"]["status"] == "blocked", newest(16))
    check("one that still waits for another issue does", newest(17)["state"] == "delivered" and fake.issues["OPS-17"]["status"] == "blocked", newest(17))

    # the second company: switched off nothing reaches it, switched on only its own does
    validate(SITE)
    call("POST", f"/api/tasks/{site}/messages", {"kind": "comment", "text": "Shorter, please."})
    script()
    states = [(x["state"], x["not_sent_reason"]) for x in call("GET", f"/api/tasks/{site}/messages")[1]["messages"]]
    check("a company switched off gets nothing, and the task says so", states == [("not_sent", "switched_off")] * 2 and not touched(fake, SITE), states)
    config.write_text(base + tables(second=True))
    validate(SITE)
    send(18, "Call it colour, not shade.")
    before = len(fake.calls)
    script()
    seen = {(k in (READ2, POST2), C2 in p or iid(SITE) in p) for k, _, p in fake.calls[before:]}
    check("switched on, each message goes to its own company with its own key", newest(SITE)["state"] == newest(18)["state"] == "delivered"
          and len(posted(SITE)) == 1 and len(posted(18)) == 1 and seen == {(True, True), (False, False)} and fake.runs.count("b1") == 1, seen)
    check("its status is as it was", fake.issues[f"WEB-{SITE}"]["status"] == "in_progress")

    # not sent, and why
    text = "Can you make this shorter?"

    def not_sent(n, why, words=text, before=lambda: None):
        status, m = send(n, words)
        before()
        script()
        m = newest(n)
        check(f"not sent: {why}", (m["state"], m["not_sent_reason"]) == ("not_sent", why) and posted(n) == [], m)
    fake.agents["a2"] = ("Builder", "paused")
    fake.issues["OPS-5"]["agent"] = "a2"
    not_sent(5, "agent_paused")
    not_sent(8, "issue_done", before=lambda: fake.issues["OPS-8"].update(status="done"))
    not_sent(9, "issue_canceled", before=lambda: fake.issues["OPS-9"].update(status="cancelled"))
    not_sent(10, "not_on_board", before=lambda: stack.sql("update items set task_id = null where external_id = 'OPS-10'"))
    not_sent(11, "review_format", words="## Review: approved")
    not_sent(12, "too_old", before=lambda: stack.sql("update runner_messages set created_at = created_at - 90000 where target = 'paperclip:OPS-12'"))
    check("a done issue takes no note", send(6, text) == (409, {"detail": "issue_done"}), send(6, text))
    check("no closed issue was reopened", [fake.issues[f"OPS-{n}"]["status"] for n in (6, 8, 9)] == ["done", "done", "cancelled"])

    # Paperclip down
    send(7, text)
    fake.down = True
    script()
    m = newest(7)
    check("Paperclip down: it stays queued and says so", (m["state"], m["held_reason"]) == ("queued", "paperclip_down"), m)
    send(13, "No hurry on this one.")
    fake.down = False
    if not failed:
        before = len(fake.calls)
        fake.issues["OPS-7"]["status"] = "in_progress"
        script()
        check("once it is back the note goes out", newest(7)["state"] == "delivered" and len(posted(7)) == 1, newest(7))
        check("an issue nobody has starts nobody", newest(13)["state"] == "delivered" and fake.runs.count(None) == 0)
        check("only the listed calls were made", {(k, m) for k, m, _ in fake.calls[before:]} <= {(READ, "GET"), (POST, "POST"), (READ2, "GET")})
    total = json.loads(json.dumps(fake.comments))
    check("nothing was queued by what Paperclip said", sum(len(posted(n)) for n in TASKS) == 8, total)
    # for a look at it: one queued, one that waits
    validate(15)
    script()
    fake.down = True
    send(7, "One more thing: put the city first.")
    script()
    send(2, "Use centimetres first, inches second.")
    validate(19)
    (where / "tasks.json").write_text(json.dumps({**key, "site": site}))


if __name__ == "__main__":
    sys.exit(main())
