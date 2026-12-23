"""A fake Paperclip for the notes script: the four calls it makes, with the effects the deployed source has (a repeated
request id returns the first comment, a person's comment starts the agent and reopens a closed issue, a paused issue
answers 409). Tests and scripts/paperclip-notes-local.py start it in a thread."""
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

C = "00000000-0000-4000-8000-000000000001"
READ, POST = "read-key", "post-key"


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
        self.agents = {"a1": ("Builder", "idle")}
        self.down = False  # every call answers 503
        self.lose_answer = False  # the next post is stored, and its answer lost
        self.refuse = {}  # method -> status
        self.before_post = None  # called when a post arrives
        self.after_post = None  # called when a post is stored, before its answer

    def add(self, n, status="in_progress", agent="a1", company=C, **more):
        self.issues[f"OPS-{n}"] = {"id": iid(n), "status": status, "agent": agent, "company": company, **more}
        return f"OPS-{n}"

    def say(self, n, text, by="agent", **more):
        row = {"id": str(uuid.uuid4()), "body": text, "authorType": by, "authorAgentId": "a1" if by == "agent" else None,
               "clientRequestId": None, "createdAt": iso(self.clock()), "deletedAt": None, "presentation": None, **more}
        self.comments.setdefault(iid(n), []).append(row)
        return row

    def answer(self, key, method, path, query, body):
        self.calls.append((key, method, path))
        if self.down:
            return 503, None
        if method in self.refuse:
            return self.refuse[method], {"error": "refused"}
        if key != (POST if method == "POST" else READ):
            return 401, {"error": "unauthorized"}
        if m := re.fullmatch(r"/api/companies/([^/]+)/agents", path):
            return 200, [{"id": i, "name": n, "status": s} for i, (n, s) in self.agents.items()]
        if m := re.fullmatch(r"/api/companies/([^/]+)/issues/chat-bootstrap", path):
            i = self.issues.get(query["ids"])
            if i is None or i["company"] != m.group(1) or i.get("private"):
                return 200, {"items": []}
            return 200, {"items": [{"ref": query["ids"], "issue": {
                "id": i["id"], "identifier": query["ids"], "companyId": i["company"], "status": i["status"],
                "assigneeAgentId": i["agent"], "conversationAgentId": None}}]}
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
            if issue["status"] in ("done", "cancelled"):
                issue["status"] = "todo"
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
