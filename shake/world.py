"""The made-up sources: Orca (two bots), GitHub issues and pull requests, and Kanban cards. A step changes them, and the real
connectors read them through the same calls they make on the owner's machine. All of it is invented."""
import contextlib
import io
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import stage  # noqa: F401 - puts the copy's own code on the path
from loopboard_connectors import cli, client, filing_reader
from loopboard_connectors import runs as connector_runs
from loopboard_connectors.contract import IngestRejected, SourceError

client.IngestClient.__init__.__kwdefaults__["sleep"] = lambda s: None  # a retry waits seconds; nothing here needs it
connector_runs.Reporter.__init__.__kwdefaults__["sleep"] = lambda s: None

BOTS = {"helper": "Helper", "second": "Second"}
REPOS = {"acme/app": "DEMO", "acme/site": "SITE"}
SYNCS = ("orca:helper", "orca:second", "github", "github-issues", "kanban")
ORCA_STATUS = ("planned", "in_progress", "waiting", "needs_you", "done", "canceled")
CARD_STATUS = ("triage", "todo", "ready", "running", "review", "blocked", "done", "archived")


def _notes() -> list[dict]:
    """Made-up design notes for the filing reader, each named after three words the titles use."""
    from syncing import WORDS
    names = [" ".join(WORDS[i:i + 3]).capitalize() for i in range(0, 90, 3)]
    return [{"ref": f"designs/{n}.md", "title": n, "about": f"How {n} work.", "role": "design", "words": filing_reader.words(n),
             "more": frozenset()} for n in names]


class Killed(BaseException):
    """The script was killed: nothing after this line of it runs."""


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def whole(x):
    """GitHub and a Kanban database hold no half of a character pair, as Orca's JSON can."""
    return x.encode("utf-16", "surrogatepass").decode("utf-16", "replace") if isinstance(x, str) else x


def card_id(n: int) -> str:
    return f"t_{n:08x}"


class World:
    def __init__(self, where: Path, board: stage.Stage):
        self.dir, self.board = where, board
        self.items, self.issues, self.prs, self.cards = {}, {}, {}, {}
        self.event = 0
        self.sent: list[tuple[str, bytes]] = []  # every request that reached the board, for one that comes late
        self.runs: list[tuple] = []
        self.notes = _notes()
        self.brought: list[bool] = []  # per `sync` step: a request with records reached the board
        conn = f'[loopboard]\nurl = "{stage.BASE}"\ntoken_env = "T"\n[general]\nhuman = "owner"\n'
        repos = "[github.repos]\n" + "".join(f'"{r}" = "{p}"\n' for r, p in REPOS.items())
        for slug, bot in BOTS.items():
            (where / f"orca-{slug}.toml").write_text(
                f'{conn}[orca]\nbot = "{bot}"\ncache = "orca-{slug}.json"\nsend_progress = true\nsend_own_comments = true\n'
                f'send_answers = true\nsend_chat = true\nsend_wait = true\n{repos}')
        (where / "github.toml").write_text(
            f'{conn}[github]\ntoken_env = "GH"\nfiling_hints = true\nlabels = true\nsend_body = true\n{repos}'
            '[github.issues]\ntoken_env = "T"\nsend_body = true\n')
        (where / "kanban.toml").write_text(
            f'{conn}[kanban]\nevents_db = "{where / "kanban.db"}"\nsend_body = true\nsend_progress = true\n[kanban.tenants]\ndemo = "DEMO"\nsite = "SITE"\n')
        (where / "kanban.db").unlink(missing_ok=True)
        self.kanban = sqlite3.connect(where / "kanban.db", isolation_level=None)
        self.kanban.execute("pragma synchronous = off")
        self.kanban.executescript("create table task_events(id integer primary key, task_id, kind, payload, created_at);"
                                  "create table task_comments(id integer primary key, task_id, author, body, created_at);")

    def close(self):
        self.kanban.close()

    @property
    def now(self) -> int:
        return self.board.now

    # --- what a step changes. A step about something that is not there does nothing, so any subset of a case still runs.

    def _next(self) -> int:
        self.event += 1
        return self.event

    def orca_new(self, n, bot="helper", title="Work", description="", status="planned", links=(), **_):
        if n not in self.items:
            ms = self.now * 1000
            self.items[n] = {"bot": bot, "events": [], "raw": {
                "number": n, "title": title, "description": description, "doneMeans": None, "status": status, "question": None, "wait": None,
                "links": self._links(links), "lastActivityAt": ms, "createdAt": ms, "updatedAt": ms, "closedAt": None,
                "chat": {"id": f"chat-{n}"}, "owner": {"name": BOTS[bot]}}}

    @staticmethod
    def _links(links):
        return [{"kind": "url", "ref": f"{stage.BASE}/#/task/{ref}"} if kind == "task" else
                {"kind": "url", "ref": f"https://github.com/{ref.replace('#', '/issues/')}"} if kind == "issue" else
                {"kind": kind, "ref": ref} for kind, ref in links]

    def _touch(self, n):
        x = self.items[n]
        x["raw"]["lastActivityAt"] = x["raw"]["updatedAt"] = max(self.now * 1000, x["raw"]["lastActivityAt"] + 1)
        return x

    def orca_comment(self, n, text="Done.", by="bot", count=1, gap=0, **_):
        """`gap`: how many seconds lie between two of them."""
        if n in self.items:
            for k in range(count):
                self.board.advance(gap if k else 0)
                x = self._touch(n)
                who = {"kind": by, **({"chatId": f"chat-{n}"} if by == "bot" else {})}
                x["events"].append({"id": f"e{self._next()}", "kind": "commented", "actor": who, "at": x["raw"]["lastActivityAt"],
                                    "data": {"text": text if count == 1 else f"{k + 1} of {count}: {text}"}})

    def orca_status(self, n, status="done", **_):
        if n in self.items:
            raw = self._touch(n)["raw"]
            raw["status"], raw["closedAt"] = status, raw["updatedAt"] if status in ("done", "canceled") else None
            raw["wait"] = {"text": "Waiting for the checks"} if status == "waiting" else None
            raw["question"] = {"text": "Which one?", "gist": "Which one?"} if status == "needs_you" else None

    def orca_title(self, n, title="Work", **_):
        if n in self.items:
            self._touch(n)["raw"]["title"] = title

    def orca_link(self, n, links=(), **_):
        if n in self.items:
            self._touch(n)["raw"]["links"] += self._links(links)

    def orca_move(self, n, bot="second", **_):
        if n in self.items:
            x = self._touch(n)
            x["bot"], x["raw"]["owner"] = bot, {"name": BOTS[bot]}

    def issue_new(self, ref, title="Issue", body="", labels=("ready-for-agent",), closed_by=(), **_):
        title, body = whole(title), whole(body)
        self.issues.setdefault(ref, {
            "number": int(ref.partition("#")[2]), "title": title, "url": f"https://github.com/{ref.replace('#', '/issues/')}", "state": "OPEN",
            "stateReason": None, "updatedAt": iso(self.now), "closedAt": None, "body": body, "author": {"login": "owner"},
            "labels": {"nodes": [{"name": x} for x in labels]}, "assignees": {"nodes": []},
            "closedByPullRequestsReferences": {"nodes": [{"number": int(p.partition("#")[2]), "repository": {"nameWithOwner": p.partition("#")[0]}}
                                                         for p in closed_by]}})

    def issue_edit(self, ref, **to):
        if ref in self.issues:
            x = self.issues[ref]
            x["updatedAt"] = iso(self.now)
            x.update({k: whole(v) for k, v in to.items() if k in ("title", "body")})
            if "labels" in to:
                x["labels"] = {"nodes": [{"name": v} for v in to["labels"]]}
            if "state" in to:
                x.update(state=to["state"], stateReason="COMPLETED" if to["state"] == "CLOSED" else "REOPENED",
                         closedAt=iso(self.now) if to["state"] == "CLOSED" else None)

    def pr_new(self, ref, title="Change", body="", branch="work", draft=False, **_):
        title, body = whole(title), whole(body)
        self.prs.setdefault(ref, {
            "number": int(ref.partition("#")[2]), "title": title, "body": body, "state": "open", "draft": draft, "merged_at": None,
            "html_url": f"https://github.com/{ref.replace('#', '/pull/')}", "updated_at": iso(self.now), "user": {"login": "owner"},
            "head": {"ref": branch, "sha": "0" * 40}, "base": {"ref": "main"}, "labels": [], "merge_commit_sha": None})

    def pr_edit(self, ref, **to):
        if ref in self.prs:
            x = self.prs[ref]
            x["updated_at"] = iso(self.now)
            x.update({k: whole(v) for k, v in to.items() if k in ("title", "body", "draft")})
            if to.get("to") == "merged":
                x.update(state="closed", merged_at=iso(self.now), merge_commit_sha="1" * 40)
            elif to.get("to") == "closed" and not x["merged_at"]:
                x["state"] = "closed"
            elif to.get("to") == "open" and not x["merged_at"]:
                x["state"] = "open"

    def card_new(self, n, title="Card", body="", status="todo", tenant="demo", **_):
        title, body = whole(title), whole(body)
        if n not in self.cards:
            self.cards[n] = {"id": card_id(n), "title": title, "body": body, "status": status, "assignee": "builder", "tenant": tenant,
                             "created_at": self.now, "started_at": None, "completed_at": None}
            self._card_event(n, "created")

    def _card_event(self, n, kind, payload=None):
        self.kanban.execute("insert into task_events values (?, ?, ?, ?, ?)",
                            (self._next(), card_id(n), kind, json.dumps(payload) if payload else None, self.now))

    def card_comment(self, n, text="Done.", count=1, gap=0, **_):
        if n in self.cards:
            for k in range(count):
                self.board.advance(gap if k else 0)
                self.kanban.execute("insert into task_comments values (?, ?, 'builder', ?, ?)",
                                    (self._next(), card_id(n), whole(text) if count == 1 else whole(f"{k + 1} of {count}: {text}"), self.now))
                self._card_event(n, "commented")

    def card_status(self, n, status="done", **_):
        if n in self.cards:
            self.cards[n]["status"] = status
            self._card_event(n, "blocked" if status == "blocked" else "status", {"kind": "needs_input", "reason": "Which size?"} if status == "blocked" else None)

    def card_title(self, n, title="Card", **_):
        if n in self.cards:
            self.cards[n]["title"] = whole(title)
            self._card_event(n, "edited")

    # --- what the connectors read

    def _orca(self, bot):
        def ok(result):
            return json.dumps({"ok": True, "result": result})

        def run(argv):
            a = argv[1:]
            if a[:3] == ["bot", "item", "list"]:
                return ok({"items": [x["raw"] for x in self.items.values() if x["bot"] == bot]})
            if a[:3] == ["bot", "item", "show"]:
                evs = self.items[int(a[3])]["events"]
                if "--after" in a:
                    ids = [e["id"] for e in evs]
                    after = a[a.index("--after") + 1]
                    evs = evs[ids.index(after) + 1:] if after in ids else evs
                return ok({"item": {}, "events": evs[:50], **({"nextCursor": evs[49]["id"]} if len(evs) > 50 else {})})
            if a[:2] == ["bot", "list"]:
                return ok({"bots": [{"name": n} for n in BOTS.values()]})
            return ok({"repos": [], "automations": []})
        return run

    def _github(self, url):
        u = urlsplit(url)
        q, parts = parse_qs(u.query), u.path.split("/")
        repo = "/".join(parts[2:4])
        if parts[4:] == ["pulls"]:
            rows = [p for r, p in self.prs.items() if r.startswith(repo + "#") and q["state"][0] in ("all", p["state"])]
            return sorted(rows, key=lambda p: p["updated_at"], reverse=q["direction"][0] == "desc")
        return {"total_count": 0, "check_runs": []} if "check-runs" in url else []

    def _graphql(self, query, v):
        if "pullRequest(number:" in query:  # can they be merged (loopboard#105)? Here they all can
            ready = {"mergeable": "MERGEABLE", "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}}
            return {"data": {"repository": {f"p{n}": ready for n in re.findall(r"p(\d+): pullRequest", query)}}}
        rows = [x for r, x in self.issues.items() if r.startswith(f"{v['owner']}/{v['name']}#") and x["state"] in v["states"]]
        return {"data": {"repository": {"issues": {"nodes": rows, "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}

    def _hermes(self, argv):
        return json.dumps(list(self.cards.values()))

    # --- one run of a connector, with what may go wrong on the way

    def sync(self, which: str, fault: str | None = None, at: int = 0, chunk: int = 100) -> int | None:
        """The connector's exit code; None when it was killed. Faults, counted from request (or source call) `at`:
        down     the source stops answering                 cut    no request reaches the board from there on
        error    the board answers 500 once                 lost   the board took it, its answer got lost once
        unheard  the board took it, no answer comes back    killed the script dies when the board took it
        `chunk` is how many records go in one request, so a small number makes a batch arrive in parts."""
        source = which.partition(":")[0]
        n = {"sent": 0, "read": 0}

        def post(url, body, headers):
            k, n["sent"] = n["sent"], n["sent"] + 1
            if fault == "cut" and k >= at:
                raise IngestRejected(0, "request failed")
            if fault == "error" and k == at:
                raise IngestRejected(500, "")
            self.sent.append((source, body))
            status, out = self.board.send("POST", url, body, source)
            if fault == "killed" and k == at:
                raise Killed
            if fault == "unheard" and k >= at or fault == "lost" and k == at:
                raise IngestRejected(0, "request failed")
            if status != 200:
                said = io.BytesIO(json.dumps(out).encode())
                raise IngestRejected(status, "", client._refusal(said) if status == client.REFUSED else "")
            return out

        def read(call):
            def go(*a):
                k, n["read"] = n["read"], n["read"] + 1
                if fault == "down" and k >= at:
                    raise SourceError("the source does not answer")
                return call(*a)
            return go
        name = f"orca-{which[5:]}" if source == "orca" else source
        file = self.dir / f"{'github' if source == 'github-issues' else name}.toml"
        client.CHUNK, before = chunk, client.CHUNK
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["sync", source, "--config", str(file)], env={"T": "x", "GH": "y"}, post=post, now=self.now,
                                run_cli=read(self._orca(which[5:]) if source == "orca" else self._hermes),
                                fetch_json=read(self._github), graphql=read(self._graphql))
        except Killed:
            code = None
        finally:
            client.CHUNK = before
        self.runs.append((which, fault, code, out.getvalue().strip()))
        return code

    # --- the filing reader: its own code, with a stand-in for each model

    def read(self, fault: str | None = None) -> None:
        """down: the first model gives no answer      second: the second one does not
        lost: the board took the answers, its reply got lost      twice: the same answers arrive again"""
        got: dict = {}

        def call(method, path, body):
            status, out = self.board.send(method, stage.BASE + path, body, "reader")
            if method == "GET":
                got.update(out)
            elif fault == "twice":
                self.board.send(method, stage.BASE + path, body, "reader")
            if status != 200 or method == "POST" and fault == "lost":
                raise IngestRejected(status if status != 200 else 0, "request failed")
            return out

        def first(prompt):
            if fault == "down":
                raise SourceError("no answer")
            rows = []
            for r in got["records"]:
                home = r["project"] or "DEMO"
                pick = {"task": stage.one_of([t["key"] for t in r["tasks"]], r["text"]),
                        "epic": stage.one_of([e["key"] for e in got["epics"] if e["project"] == home], r["text"]),
                        "note": stage.one_of([n["ref"] for n in filing_reader.near(r["text"], self.notes)], r["text"])}
                sure = 50 if len(r["text"]) % 4 == 0 else 95
                rows.append({"ref": r["ref"], "project": home, "why": "Said so.", **pick, **{f"{k}_sure": sure for k in ("project", *pick)},
                             "goal": r["text"][:60], "done_when": r["text"][-60:]})
            return json.dumps(rows if got["records"] else [
                {"project": got["loose"][0]["project"], "title": "Together", "goal": "One thing.", "members": [t["key"] for t in got["loose"]]}])
        self.board.second_down = fault == "second"
        try:
            filing_reader.run(call, first, self.notes)
        except (SourceError, IngestRejected) as e:
            if isinstance(e, IngestRejected) and e.status:
                raise
        finally:
            self.board.second_down = False

    def undo(self, back: int) -> None:
        """A person takes back one of the reader's filings."""
        rows = [a for a in self.board.call("GET", "/api/filing-suggestions")["auto"] if a["by_reader"]]
        if rows:
            self.board.send("POST", f"{stage.BASE}/api/filing-suggestions/{rows[back % len(rows)]['id']}/undo", None, "ui")

    def late(self, source: str, back: int) -> None:
        """An old request of this source arrives (again), after newer ones."""
        old = [b for s, b in self.sent if s == source]
        if old:
            self.board.send("POST", stage.BASE + "/api/ingest", old[-1 - back % len(old)], source)


def refs_of(raw: dict) -> list[str]:
    """The GitHub issues an Orca item links, as `github-issues <owner/repo>#<n>`."""
    return [f"github-issues {m[1]}#{m[2]}" for x in raw["links"] if (m := re.fullmatch(r"https://github\.com/(.+)/issues/(\d+)", x["ref"]))]
