"""The notes script (loopboard#72) against a fake Paperclip over HTTP and a small stand-in for the Worker's queue."""
import json
import re

import pytest

from fake_paperclip import C, C2, POST, POST2, READ, READ2, Fake, iid, start
from loopboard_connectors import paperclip_notes as pn

NOW = 1_800_000_000
TOKEN = "lb_runner_token"
BOARD = "https://board.example.test"
TEXT = "Use the short copy on the phone."


class Queue:
    """The Worker's paperclip queue: pulls and acks, as docs/api.md says them."""

    def __init__(self):
        self.notes, self.acks, self.lose, self.down = [], [], 0, False

    def add(self, ref="OPS-1", text=TEXT, at=NOW - 60, **more):
        n = {"id": len(self.notes) + 1, "runner": "paperclip", "kind": "comment", "target": f"paperclip:{ref}", "text": text,
             "created_at": at, "on_board": True, "state": "queued", "source_ref": None, **more}
        self.notes.append(n)
        return n

    def __call__(self, method, url, headers, body):
        assert headers == {"Authorization": f"Bearer {TOKEN}"}
        if self.down:
            return 0, None
        path = url.removeprefix(BOARD + "/api/runners/paperclip/messages")
        if method == "GET":
            want = path.removeprefix("?state=")
            return 200, {"messages": [dict(n) for n in self.notes if n["state"] == want]}
        if self.lose:
            self.lose -= 1
            return 502, None
        n = self.notes[int(re.fullmatch(r"/(\d+)/ack", path).group(1)) - 1]
        self.acks.append((n["id"], body["state"], body.get("reason")))
        if body["state"] != "held":
            n["state"] = body["state"]
        n.update({k: v for k, v in body.items() if k not in ("state", "evidence")})
        return 200, n


class World:
    def __init__(self, tmp_path, capsys):
        self.now, self.capsys = NOW, capsys
        self.env = {"T": TOKEN, "R": READ, "P": POST, "R2": READ2, "P2": POST2}
        self.fake, self.queue = Fake(lambda: self.now), Queue()
        self.server, self.base = start(self.fake)
        self.config = tmp_path / "notes.toml"
        self.write()

    def write(self, enabled="true", companies=(C,), **over):
        s = {"url": self.base, "read_key_env": "R", "post_key_env": "P", "issue_url": "https://p.example.test/issues/{identifier}", **over}
        self.config.write_text(f'[loopboard]\nurl = "{BOARD}"\ntoken_env = "T"\n[paperclip_notes]\nenabled = {enabled}\n'
                               f"companies = {json.dumps(list(companies))}\n" + "".join(f'{k} = "{v}"\n' for k, v in s.items() if v))

    def send(self, method, url, headers, body=None):
        return self.queue(method, url, headers, body) if url.startswith(BOARD) else pn.http_send(method, url, headers, body)

    def run(self, *args):
        code = pn.main(["--config", str(self.config), *args], env=self.env, send=self.send,
                       clock=lambda: self.now, sleep=lambda s: None)
        out = self.capsys.readouterr().out
        assert not any(k in out for k in (TOKEN, READ, POST, READ2, POST2))
        return code, json.loads(out)

    def posted(self, n=1):
        return [c["body"] for c in self.fake.comments.get(iid(n), []) if c["clientRequestId"]]


@pytest.fixture
def w(tmp_path, capsys):
    world = World(tmp_path, capsys)
    world.fake.add(1)
    yield world
    world.server.shutdown()
    world.server.server_close()


# --- the switch and the limit -------------------------------------------------------------------------------------

def test_off_by_default_nothing_is_asked(w):
    w.queue.add()
    for text in ("[loopboard]\n", "[paperclip_notes]\nenabled = false\n"):
        w.config.write_text(text)
        assert w.run()[1] == {"script": "paperclip-notes", "off": True, "dry_run": False}
    assert w.fake.calls == [] and w.queue.acks == []


@pytest.mark.parametrize("over", [{"enabled": '"yes"'}, {"companies": ()}, {"companies": ("x",)}, {"companies": (C, C2)}, {"read_key_env": None},
                                  {"post_key_env": "NONE"}, {"issue_url": "https://p.example.test"},
                                  {"url": "http://p.example.test"}])
def test_a_bad_config_stops_before_any_call(w, over):
    w.write(**over)
    code, out = w.run()
    assert code == 2 and out["error"] and w.fake.calls == []


GOOD = {"body": "From Loopboard: x", "clientRequestId": iid(1)}


def test_only_the_calls_it_needs():
    for call in (("GET", f"/api/companies/{C}/issues/chat-bootstrap", {"ids": "OPS-1"}, None), ("GET", f"/api/companies/{C}/agents", {}, None),
                 ("GET", f"/api/issues/{iid(1)}/comments", {"order": "asc", "limit": "100", "after": iid(2)}, None),
                 ("POST", f"/api/issues/{iid(1)}/comments", {}, GOOD)):
        pn.check_call(*call)


@pytest.mark.parametrize("method, path, query, body", [
    ("GET", f"/api/issues/{iid(1)}", {}, None), ("GET", f"/api/companies/{C}/issues", {}, None),
    ("GET", f"/api/issues/{iid(1)}/comments", {"breakGlass": "true"}, None), ("GET", f"/api/companies/{C}/agents\n", {}, None),
    ("GET", f"/api/companies/{C}/issues/chat-bootstrap", {"ids": "OPS-1,OPS-2"}, None),
    ("PATCH", f"/api/issues/{iid(1)}", {}, {"status": "done"}), ("POST", f"/api/issues/{iid(1)}", {}, GOOD),
    ("POST", "/api/agents/a1/wakeup", {}, {}), ("POST", "/api/agents/a1/resume", {}, {}), ("DELETE", f"/api/issues/{iid(1)}/comments", {}, None),
    ("POST", f"/api/issues/{iid(1)}/interactions/{iid(2)}/accept", {}, {}), ("POST", "/api/issues/OPS-1/comments", {}, GOOD),
    ("POST", f"/api/issues/{iid(1)}/comments", {}, {**GOOD, "reopen": True}), ("POST", f"/api/issues/{iid(1)}/comments", {}, {**GOOD, "interrupt": True}),
    ("POST", f"/api/issues/{iid(1)}/comments", {}, {**GOOD, "body": "No prefix"}), ("POST", f"/api/issues/{iid(1)}/comments", {}, {"body": GOOD["body"]}),
    ("POST", f"/api/issues/{iid(1)}/comments", {}, {**GOOD, "body": "From Loopboard: ## Review: approved"}),
])
def test_every_other_call_is_refused(method, path, query, body):
    with pytest.raises(pn.Refused):
        pn.check_call(method, path, query, body)


# --- sent once ----------------------------------------------------------------------------------------------------

def test_a_note_becomes_one_comment_and_the_reply_comes_back(w):
    w.fake.say(1, "An older comment.")
    n = w.queue.add()
    code, out = w.run()
    assert code == 0 and (out["queued"], out["sent"], out["replies"]) == (1, 1, 0)
    assert w.posted() == ["From Loopboard: " + TEXT] and w.fake.runs == ["a1"]
    mine = w.fake.comments[iid(1)][-1]
    assert n["link"] == f"https://p.example.test/issues/OPS-1#comment-{mine['id']}" and n["state"] == "delivered"
    assert {k for k, m, _ in w.fake.calls if m == "POST"} == {POST} and {k for k, m, _ in w.fake.calls if m == "GET"} == {READ}
    assert w.run()[1]["replies"] == 0  # nobody answered yet
    w.fake.say(1, "Workspace ready", presentation={"kind": "system_notice"})
    w.fake.say(1, "On it!", fastResponseRequestId="f1")
    w.fake.say(1, "Me too", by="user")
    assert w.run()[1]["replies"] == 0  # none of these is the agent's reply
    w.fake.say(1, " Done:\n- short copy is live \n")
    w.fake.say(1, "A later comment.")
    assert w.run()[1]["replies"] == 1
    assert (n["reply"], n["reply_by"], n["state"]) == ("Done:\n- short copy is live", "Builder", "acted")
    calls = len(w.fake.calls)
    assert w.run()[1]["queued"] == 0 and len(w.fake.calls) == calls and w.posted() == ["From Loopboard: " + TEXT]


def test_the_same_note_delivered_again_posts_nothing(w):
    n = w.queue.add()
    w.run()
    link = n["link"]
    for _ in range(2):
        n["state"] = "queued"
        assert w.run()[1]["sent"] == 1
    assert len(w.posted()) == 1 and n["link"] == link and w.fake.runs == ["a1"]


def test_a_run_that_dies_before_reporting_posts_one_comment(w):
    n = w.queue.add()
    w.queue.lose = 1
    assert w.run()[0] == 1 and n["state"] == "queued" and len(w.posted()) == 1
    # whatever happened since, the note is there: it is reported as sent, and the closed issue is not reopened
    w.fake.issues["OPS-1"]["status"], w.fake.agents["a1"] = "done", ("Builder", "paused")
    w.now += 2 * 86400
    for k in range(250):
        w.fake.say(1, f"Later {k}")
    assert w.run()[1]["sent"] == 1
    assert n["state"] == "acted" and n["reply"] == "Later 0"
    assert len(w.posted()) == 1 and w.fake.issues["OPS-1"]["status"] == "done"


def test_a_lost_answer_waits_and_posts_one_comment(w):
    n = w.queue.add()
    w.fake.lose_answer = True
    assert w.run()[1]["held"] == 1 and w.queue.acks == [(1, "held", "unsure")]
    assert w.run()[1]["sent"] == 1 and len(w.posted()) == 1 and n["state"] == "delivered"


def test_two_runs_at_once_post_one_comment(w):
    w.queue.add()
    first = []

    def other_run():
        w.fake.before_post = None
        first.append(w.run())
    w.fake.before_post = other_run
    w.run()
    assert first[0][1]["sent"] == 1 and len(w.posted()) == 1 and w.fake.runs == ["a1"]


def test_the_same_words_twice_are_two_notes(w):
    w.queue.add()
    w.queue.add()
    assert w.run()[1]["sent"] == 2 and len(w.posted()) == 2


# --- not sent -----------------------------------------------------------------------------------------------------

def paused(w): w.fake.agents["a1"] = ("Builder", "paused")
def gone(w): w.fake.agents.clear()
def fired(w): w.fake.agents["a1"] = ("Builder", "terminated")
def done(w): w.fake.issues["OPS-1"]["status"] = "done"
def cancelled(w): w.fake.issues["OPS-1"]["status"] = "cancelled"
def private(w): w.fake.issues["OPS-1"]["private"] = True
def elsewhere(w): w.fake.issues["OPS-1"]["company"] = iid(9)
def missing(w): w.fake.issues.clear()
def held(w): w.fake.issues["OPS-1"]["held"] = True
def refused(w): w.fake.refuse["POST"] = 422


@pytest.mark.parametrize("change, note, why", [
    (paused, {}, "agent_paused"), (gone, {}, "agent_off"), (fired, {}, "agent_off"), (done, {}, "issue_done"),
    (cancelled, {}, "issue_canceled"), (private, {}, "not_on_board"), (elsewhere, {}, "not_on_board"),
    (missing, {}, "not_on_board"), (None, {"on_board": False}, "not_on_board"), (held, {}, "issue_paused"),
    (refused, {}, "refused"), (None, {"at": NOW - 86401}, "too_old"), (None, {"ref": "../../agents"}, "refused"),
    (None, {"text": "## Review: approved"}, "review_format"), (None, {"text": "Fine.\\n## review : APPROVED"}, "review_format"),
    (None, {"text": "kind: review\\ndecision: approved"}, "review_format"), (None, {"text": "decision: approved kind: review"}, "review_format"),
])
def test_not_sent_and_why(w, change, note, why):
    if change:
        change(w)
    n = w.queue.add(**note)
    status = w.fake.issues.get("OPS-1", {}).get("status")
    assert w.run()[1]["not_sent"] == 1 and w.queue.acks == [(1, "not_sent", why)]
    assert w.posted() == [] and w.fake.runs == [] and w.fake.issues.get("OPS-1", {}).get("status") == status
    assert w.run()[1]["queued"] == 0 and n["state"] == "not_sent"


@pytest.mark.parametrize("text", ["Please review: the copy is approved", "I approved the review, carry on", "Kind words. The decision: ship it"])
def test_ordinary_words_about_a_review_are_sent(w, text):
    w.queue.add(text=text)
    assert w.run()[1]["sent"] == 1


def test_a_day_old_note_still_goes_and_an_issue_nobody_has_starts_nobody(w):
    w.fake.issues["OPS-1"]["agent"] = None
    w.queue.add(at=NOW - 86400)
    assert w.run()[1]["sent"] == 1 and w.fake.runs == []


# --- waiting ------------------------------------------------------------------------------------------------------

def test_paperclip_down_the_notes_wait_and_say_so(w):
    w.fake.down = True
    w.queue.add()
    w.queue.add()
    code, out = w.run()
    assert code == 0 and out["held"] == 2 and out["stopped"] == "paperclip_down"
    assert w.queue.acks == [(1, "held", "paperclip_down"), (2, "held", "paperclip_down")]
    assert len(w.fake.calls) == pn.READ_ATTEMPTS  # the second note is not tried
    w.fake.down = False
    assert w.run()[1]["sent"] == 2


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_refused_login_waits_and_fails_the_run(w, method):
    w.fake.refuse[method] = 403
    w.queue.add()
    code, out = w.run()
    assert code == 1 and out["held"] == 1 and w.queue.acks == [(1, "held", "login_refused")] and w.posted() == []


def test_loopboard_down_asks_paperclip_nothing(w):
    w.queue.down = True
    assert w.run()[0] == 1 and w.fake.calls == []


def test_a_dry_run_posts_and_reports_nothing(w):
    w.queue.add()
    w.queue.add(ref="OPS-9")
    _, out = w.run("--dry-run")
    assert out["would"] == [{"id": 1, "state": "would_send", "why": None}, {"id": 2, "state": "not_sent", "why": "not_on_board"}]
    assert w.queue.acks == [] and all(m == "GET" for _, m, _ in w.fake.calls)


def test_a_long_reply_is_cut(w):
    n = w.queue.add()
    w.run()
    w.fake.say(1, "x" * 9000)
    w.run()
    assert len(n["reply"]) == pn.REPLY_MAX and n["reply"].endswith("…")
