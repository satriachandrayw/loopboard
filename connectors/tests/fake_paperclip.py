"""A fake Paperclip for the notes script: the calls it makes, with the effects the deployed source has (a repeated
request id returns the first comment, a person's comment starts the agent and reopens a closed issue, a paused issue
answers 409; a question card takes one answer and refuses the next; a person's comment sets a blocked issue of an agent to
todo when nothing blocks it any more, and one whose agent is about to retry a run, and withdraws a question that allows it: routes/issues.ts
of 2026.1221.0). Each company has its own agents and keys. Tests and scripts/paperclip-notes-local.py start it in a thread."""
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

C = "00000000-0000-4000-8000-000000000001"
C2 = "00000000-0000-4000-8000-000000000002"
READ, POST = "read-key", "post-key"
READ2, POST2 = "second-read-key", "second-post-key"


def iid(n):
    return f"00000000-0000-4000-8000-0000000b{n:04d}"


def iso(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class Fake:
    """The server's data. `issues` {ref: {id, status, agent, held}}, `agents` {id: (name, status)}, `comments` {issue id:
    [comment, oldest first]}, `runs` the agents a comment started, `calls` every (key, method, path)."""

    def __init__(self, clock):
        self.clock = clock
        self.issues, self.comments, self.runs, self.calls = {}, {}, [], []
        self.cards = {}  # issue id -> [question card, oldest first]
        self.presses = []  # every answer a card took from a call: (card id, action, body)
        self.agents = {"a1": ("Builder", "idle")}
        self.staff = {C2: {"b1": ("Writer", "idle")}}  # the agents of a company that is not the first
        self.keys = {C: (READ, POST), C2: (READ2, POST2)}
        self.down = False  # every call answers 503
        self.lose_answer = False  # the next post is stored, and its answer lost
        self.refuse = {}  # method -> status
        self.before_post = None  # called when a post arrives
        self.after_post = None  # called when a post is stored, before its answer

    def add(self, n, status="in_progress", agent="a1", company=C, prefix="OPS", **more):
        """`blockers`: how many open issues it waits for; `retry`: its agent's last run is about to be tried again."""
        self.issues[f"{prefix}-{n}"] = {"id": iid(n), "status": status, "agent": agent, "company": company, **more}
        return f"{prefix}-{n}"

    def moves_to_todo(self, i):
        if i["agent"] and i["status"] == "blocked":
            return not i.get("blockers")
        return bool(i["agent"]) and i["status"] == "in_progress" and bool(i.get("retry"))

    def say(self, n, text, by="agent", **more):
        row = {"id": str(uuid.uuid4()), "body": text, "authorType": by, "authorAgentId": "a1" if by == "agent" else None,
               "clientRequestId": None, "createdAt": iso(self.clock()), "deletedAt": None, "presentation": None, **more}
        self.comments.setdefault(iid(n), []).append(row)
        return row

    def ask(self, n, k=1, payload=None, kind="request_confirmation", **more):
        """A question card on issue `n`, pending."""
        x = {"id": f"{k:08x}-0000-4000-8000-00000000{n:04d}", "kind": kind, "status": "pending", "title": "Merge PR #7", "summary": None,
             "payload": payload or {"version": 1, "prompt": "Did you merge PR #7?", "acceptLabel": "Yes, merged", "rejectLabel": "Not yet"},
             "result": None, "createdByAgentId": "a1", "createdAt": iso(self.clock() - 3600), "resolvedAt": None, "resolvedByUserId": None, **more}
        self.cards.setdefault(iid(n), []).append(x)
        return x

    def settle(self, x, action, body, user="u1"):
        x["status"] = {"accept": "accepted", "reject": "rejected", "respond": "answered"}[action]
        x["result"] = {"version": 1, "outcome": x["status"], **({"selectedOptionIds": body["selectedOptionIds"]} if "selectedOptionIds" in body else {}),
                       **({"reason": body.get("reason")} if action == "reject" else {}), **({"answers": body["answers"]} if action == "respond" else {})}
        x["resolvedAt"], x["resolvedByUserId"] = iso(self.clock()), user

    def press(self, issue, x, action, body):
        if self.before_post:
            self.before_post()
        if issue["status"] in ("done", "cancelled"):
            return 409, {"error": "closed", "details": {"code": "interaction_issue_closed"}}
        if x["status"] != "pending":
            return 409, {"error": "Interaction has already been resolved", "details": {"code": "interaction_already_resolved"}}
        if issue.get("saving") and action == "accept":
            return 409, {"error": "not finished syncing", "details": {"executionWorkspaceId": "w1", "sourceRunId": "r1"}}
        self.settle(x, action, body)
        self.presses.append((x["id"], action, body))
        self.runs.append(issue["agent"] or x["createdByAgentId"])
        if self.after_post:
            self.after_post()
        if self.lose_answer:
            self.lose_answer = False
            return 0, None
        return 200, x

    def answer(self, key, method, path, query, body):
        self.calls.append((key, method, path))
        if self.down:
            return 503, None
        if method in self.refuse:
            return self.refuse[method], {"error": "refused"}
        m = re.match(r"/api/(companies|issues)/([^/]+)/", path)
        company = m and (m.group(2) if m.group(1) == "companies" else next((i["company"] for i in self.issues.values() if i["id"] == m.group(2)), C))
        if key != self.keys.get(company, (READ, POST))[method == "POST"]:
            return 401, {"error": "unauthorized"}
        if m := re.fullmatch(r"/api/companies/([^/]+)/agents", path):
            return 200, [{"id": i, "name": n, "status": s} for i, (n, s) in self.staff.get(m.group(1), self.agents).items()]
        if m := re.fullmatch(r"/api/issues/([^/]+)/diagnostics/blockers", path):
            n = next((i.get("blockers") or 0 for i in self.issues.values() if i["id"] == m.group(1)), None)
            return (404, {"error": "Issue not found"}) if n is None else (200, {"readiness": {"unresolvedBlockerCount": n}, "blockers": []})
        if m := re.fullmatch(r"/api/companies/([^/]+)/issues/chat-bootstrap", path):
            i = self.issues.get(query["ids"])
            if i is None or i["company"] != m.group(1) or i.get("private"):
                return 200, {"items": []}
            return 200, {"items": [{"ref": query["ids"], "issue": {
                "id": i["id"], "identifier": query["ids"], "companyId": i["company"], "status": i["status"],
                "assigneeAgentId": i["agent"], "conversationAgentId": None}, "interactions": json.loads(json.dumps(self.cards.get(i["id"], []))),
                "recentRuns": [{"status": "scheduled_retry", "agentId": i["agent"]}] if i.get("retry") else []}]}
        if m := re.fullmatch(r"/api/issues/([^/]+)/interactions/([^/]+)/(accept|reject|respond)", path):
            issue = next((i for i in self.issues.values() if i["id"] == m.group(1)), None)
            x = next((c for c in self.cards.get(m.group(1), []) if c["id"] == m.group(2)), None)
            return self.press(issue, x, m.group(3), body) if issue and x and method == "POST" else (404, {"error": "not found"})
        m = re.fullmatch(r"/api/issues/([^/]+)/comments", path)
        issue = next((i for i in self.issues.values() if m and i["id"] == m.group(1)), None)
        if issue is None:
            return 404, {"error": "Issue not found"}
        rows = self.comments.setdefault(issue["id"], [])
        if method == "GET":
            rows = rows if query.get("order") == "asc" else rows[::-1]
            if "after" in query:
                at = next((k for k, c in enumerate(rows) if c["id"] == query["after"]), len(rows))
                rows = rows[at + 1:]
            return 200, rows[:int(query["limit"])]
        if self.before_post:
            self.before_post()
        first = next((c for c in rows if c["clientRequestId"] == body["clientRequestId"]), None)
        if first is None:
            if issue.get("held"):
                return 409, {"error": "Task is paused.", "details": {"issueId": issue["id"], "holdId": "h1"}}
            first = {"id": str(uuid.uuid4()), "body": body["body"], "authorType": "user", "authorAgentId": None,
                     "clientRequestId": body["clientRequestId"], "createdAt": iso(self.clock()), "deletedAt": None,
                     "presentation": None}
            rows.append(first)
            if issue["status"] in ("done", "cancelled") or self.moves_to_todo(issue):
                issue["status"] = "todo"
            for x in self.cards.get(issue["id"], []):
                if x["status"] == "pending" and x["payload"].get("supersedeOnUserComment"):
                    x["status"] = "expired"
            if issue["agent"]:
                self.runs.append(issue["agent"])
        elif first["body"] != body["body"]:
            return 409, {"error": "Message request ID was already used for different content"}
        if self.after_post:
            self.after_post()
        if self.lose_answer:
            self.lose_answer = False
            return 0, None
        return 201, first


def serve(fake):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlsplit(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            status, data = fake.answer((self.headers.get("Authorization") or "").removeprefix("Bearer "), self.command, u.path,
                                       {k: v[0] for k, v in parse_qs(u.query).items()}, body)
            if status == 0:
                self.close_connection = True
                return
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except OSError:
                pass  # the caller is gone
        do_POST = do_GET

        def log_message(self, *a):
            pass
    return ThreadingHTTPServer(("127.0.0.1", 0), H)


def start(fake):
    server = serve(fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"
