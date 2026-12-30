"""Arrival and filing: random changes at the made-up sources, brought to the board by connector runs that go wrong. When it
is quiet again the board must show what it shows after the same changes sent once and in order, and what the sources say."""
import json
import random
import re
import tempfile
from collections import Counter
from pathlib import Path

import known
import stage
from loopboard_connectors.plainline import plain_line
from world import CARD_STATUS, ORCA_STATUS, SYNCS, World, card_id, refs_of, whole

# The board every case starts with. DEMO-E3 is canceled; DEMO-3 has no epic.
EPICS = {"DEMO-E1": "Lanterns", "DEMO-E2": "Orchards", "DEMO-E3": "Dropped", "SITE-E1": "Harbours"}
TASKS = {"DEMO-1": "DEMO-E1", "DEMO-2": "DEMO-E2", "DEMO-3": None, "SITE-1": "SITE-E1"}
KEY = re.compile(r"(?<![A-Za-z0-9_-])(?:DEMO|SITE)-E?\d+(?![A-Za-z0-9_-])")
# Many, for the board files work with alike titles together (known.py).
WORDS = tuple("""amber basket copper drizzle ember fennel gravel hazel indigo juniper kettle lichen marble nettle orchid pepper quartz raven
saffron thistle umber velvet walnut yarrow zephyr anchor bramble candle dahlia easel falcon garnet harbour ivory jasmine kelp lantern mango
nutmeg olive parsley quilt ribbon sparrow timber urchin violin willow acorn beacon cobalt dune elder flint ginger heron inkwell jigsaw kite
lagoon meadow needle opal plum quill ripple sable tulip vessel wicker badger clover domino engine ferry goblet hammock island jacket ladle
magnet noodle otter pebble rocket saddle tunnel vapour whistle bishop cactus dagger emerald fossil glacier helmet""".split())
STRANGE = ("", "   ", "\u0000", "a\u0000b", "\ud800", "\U0001f600" * 80, "\u202eabc\u202c", "x" * 5000, "<b>bold</b> & \"quotes\" 'single'",
           "line one\n\nline two", "\r\n", "'; drop table items; --", "0", "null", "\u00a0", "D-12 and D-13", "a\u2028b", "[DEMO-1]", "[DEMO-1", "# Epic: DEMO-E1",
           "[] ", "Epic:", "-", "%s {0} \\n")
EMPTY = "task with no record"
FAULTS = ("down", "cut", "error", "lost", "unheard", "killed")
QUIET_STEPS = ("sync", "late", "cron", "wait", "read", "undo")  # not a change at a source, so the clean run leaves them out
READS = (None, None, None, "down", "second", "lost", "twice")
WAIT = 50 * 60  # past the 45 minutes an Orca item waits for the issue it links


# --- making a case

class Maker:
    def __init__(self, rng: random.Random, plain=False):
        self.r, self.steps, self.strange = rng, [], ("Plain words.",) if plain else STRANGE
        self.names = {"orca": [], "issue": [], "pr": [], "card": []}

    def words(self):
        return " ".join(self.r.sample(WORDS, 3)).capitalize()

    def text(self):
        return self.r.choice(self.strange) if self.r.random() < .12 else self.words() + "."

    def title(self):
        r = self.r.random()
        # None of the sources makes a record without a title; the board says no to one, by name.
        plain = self.r.choice([x for x in self.strange if x.strip()]) if self.r.random() < .06 else self.words()
        if r < .5:
            return plain
        key = self.r.choice([*TASKS, *EPICS, "DEMO-900", "DEMO-E90", "NOPE-1"])
        return f"[{key}] {plain}" if r < .85 else f"{plain} for {key}" if r < .95 else f"{plain} {key} {self.r.choice([*TASKS])}"

    def body(self):
        r, key = self.r.random(), self.r.choice([*EPICS, "DEMO-E90", "none", "none yet"])
        said = f"Epic: {key}\n\n" if r < .25 else ""
        part = f"\n\nPart of #{self.r.randint(1, 4)}" if self.r.random() < .08 else ""
        return said + self.text() + part

    def links(self):
        out = []
        for _ in range(self.r.choice([0, 1, 1, 1, 2, 3])):
            kind = self.r.choice(["pr", "issue", "issue", "task"])
            out.append([kind, self.r.choice([*TASKS, "DEMO-900"]) if kind == "task" else self.ref("issue" if kind == "issue" else "pr")])
        return out

    def ref(self, kind):
        """One the case has already, or one that may still come."""
        if self.names[kind] and self.r.random() < .8:
            return self.r.choice(self.names[kind])
        base = 0 if kind == "issue" else 10
        return f"{self.r.choice(['acme/app', 'acme/app', 'acme/site'])}#{base + self.r.randint(1, 4)}"

    def add(self, do, **kw):
        self.steps.append({"do": do, "dt": self.r.choice([0, 0, 1, 20, 300, 4000]), **kw})

    def change(self):
        r, kind = self.r, self.r.choice(["orca", "orca", "orca", "issue", "pr", "card"])
        have = self.names[kind]
        if not have or len(have) < 3 and r.random() < .4:
            return self.new(kind)
        n = r.choice(have)
        if kind == "orca":
            do = r.choice(["comment", "comment", "comment", "status", "status", "title", "link", "move", "file"])
            if do == "comment":
                self.add("orca_comment", n=n, text=self.text(), by=r.choice(["bot", "bot", "owner"]), count=r.choice([1, 1, 2, 7, 13]), gap=r.choice([0, 1]))
            elif do == "status":
                self.add("orca_status", n=n, status=r.choice(ORCA_STATUS))
            elif do == "title":
                self.add("orca_title", n=n, title=self.title())
            elif do == "link":
                self.add("orca_link", n=n, links=self.links())
            elif do == "move":
                self.add("orca_move", n=n, bot=r.choice(["helper", "second"]))
            else:
                self.file("orca", n)
        elif kind == "issue":
            do = r.choice(["title", "body", "close", "open", "labels", "file"])
            if do == "file":
                return self.file("github-issues", n)
            self.add("issue_edit", ref=n, **{"title": {"title": self.title()}, "body": {"body": self.body()}, "close": {"state": "CLOSED"},
                                             "open": {"state": "OPEN"}, "labels": {"labels": r.sample(["blocked", "needs-info", "ready-for-agent", "bug"], 2)}}[do])
        elif kind == "pr":
            do = r.choice(["title", "body", "merged", "closed", "open", "file"])
            if do == "file":
                return self.file("github", n)
            self.add("pr_edit", ref=n, **({"title": self.title()} if do == "title" else {"body": self.body()} if do == "body" else {"to": do}))
        else:
            do = r.choice(["comment", "comment", "status", "status", "title", "file"])
            if do == "file":
                return self.file("kanban", n)
            self.add(f"card_{do}", n=n, **({"text": self.text(), "count": r.choice([1, 1, 3, 8]), "gap": r.choice([0, 1, 1])} if do == "comment" else
                                           {"status": r.choice(CARD_STATUS)} if do == "status" else {"title": self.title()}))

    def new(self, kind):
        r = self.r
        if kind == "orca":
            n = len(self.names[kind]) + 1
            self.add("orca_new", n=n, bot=r.choice(["helper", "helper", "second"]), title=self.title(), description=self.body(),
                     status=r.choice(ORCA_STATUS[:4]), links=self.links())
        elif kind == "card":
            n = len(self.names[kind]) + 1
            self.add("card_new", n=n, title=self.title(), body=self.body(), status=r.choice(CARD_STATUS[:6]))
        else:
            n = self.ref(kind)
            if n in self.names[kind]:
                return
            if kind == "issue":
                self.add("issue_new", ref=n, title=self.title(), body=self.body(), labels=r.choice([[], ["ready-for-agent"]]),
                         closed_by=[self.ref("pr")] if r.random() < .3 else [])
            else:
                closes = f"\n\nCloses #{self.ref('issue').partition('#')[2]}" if r.random() < .4 else ""
                self.add("pr_new", ref=n, title=self.title(), body=self.body() + closes, draft=r.random() < .2,
                         branch=f"wt/{card_id(r.randint(1, 2))}" if r.random() < .3 else f"topic-{n[-2:].strip('#')}-{r.choice(WORDS)}")
        self.names[kind].append(n)

    def twins(self):
        """A new item with the words of a task that is there already, and a scheduled pass between its issue's arrival and the
        item's next sync (GitHub issue #112). Its issue numbers are of no other step."""
        r, title = self.r, self.words()
        bot, first = r.choice(["helper", "second"]), len(self.names["orca"]) + 1

        def soon(do, **kw):
            self.steps.append({"do": do, "dt": r.choice([1, 20, 150, 300]), **kw})
        soon("orca_new", n=first, bot=bot, title=title, description="", status="in_progress", links=[r.choice([["pr", "acme/app#15"], ["issue", "acme/app#5"]])])
        self.steps.append({"do": "wait", "dt": 60})
        soon("sync", which=f"orca:{bot}", fault=None, at=0, chunk=100)
        self.steps.append({"do": "wait", "dt": WAIT})  # it waited for its issue, in vain
        soon("sync", which=f"orca:{bot}", fault=None, at=0, chunk=100)
        soon("orca_new", n=first + 1, bot=bot, title=title, description="", status="in_progress", links=[["issue", "acme/app#6"]])
        soon("sync", which=f"orca:{bot}", fault=None, at=0, chunk=100)
        soon("issue_new", ref="acme/app#6", title=self.words(), body="", labels=r.choice([[], ["ready-for-agent"]]), closed_by=[])
        soon("sync", which="github-issues", fault=None, at=0, chunk=100)
        soon("cron")
        soon("sync", which=f"orca:{bot}", fault=None, at=0, chunk=100)
        self.names["orca"] += [first, first + 1]
        self.names["issue"].append("acme/app#6")

    def file(self, source, n):
        how, to = self.r.choice([("task", self.r.choice([*TASKS])), ("epic", "DEMO-E2"), ("standalone", "DEMO"), ("ignored", None)])
        self.add("file", source=source, n=n, how=how, to=to)


def make(seed: int, plain: bool = False) -> list[dict]:
    """The case of this seed. `plain`: without the strange texts."""
    m = Maker(random.Random(seed), plain)
    r = m.r
    for _ in range(r.randint(2, 12)):
        m.change()
        while r.random() < .5:
            x = r.random()
            if x < .72:
                fault = r.choice(FAULTS) if r.random() < .5 else None
                m.add("sync", which=r.choice(SYNCS), fault=fault, at=r.choice([0, 0, 1, 2]) if fault else 0, chunk=r.choice([100, 100, 1, 2]))
            elif x < .84:
                m.add("late", source=r.choice(["orca", "orca", "github", "github-issues", "kanban"]), back=r.randint(0, 5))
            elif x < .89:
                m.add("cron")
            elif x < .97:
                m.add("read", fault=r.choice(READS))
            else:
                m.add("undo", back=r.randint(0, 3))
    if r.random() < .15:
        m.twins()
    return m.steps


# --- running it

TOUCHES = {"issue": ("github-issues",), "pr": ("github",), "card": ("kanban",), "orca": ("orca:helper", "orca:second")}


def ext_of(w: World, source: str, n) -> str | None:
    if source == "orca":
        return f"{w.items[n]['bot']}#{n}" if n in w.items else None
    if source == "kanban":
        return card_id(n) if n in w.cards else None
    return n if n in (w.issues if source == "github-issues" else w.prs) else None


def set_up(b: stage.Stage):
    b.reset()
    for p in ("DEMO", "SITE"):
        b.call("POST", "/api/projects", {"key": p, "name": p.title()})
    for key, title in EPICS.items():
        made = b.call("POST", f"/api/projects/{key[:4]}/epics", {
            "title": title, "goal": f"{title} work well.", "stage": "build", "waiting_on": "agent:builder"})["key"]
        assert made == key, made
    b.call("PATCH", "/api/epics/DEMO-E3", {"manual_column": "canceled"})
    for key, epic in TASKS.items():
        made = b.call("POST", f"/api/projects/{key[:4]}/tasks", {
            "summary": f"Seeded {key[-1]}", "description": "Made up.", "done_when": "It is there.", "owner": "agent:builder",
            "waiting_on": "agent:builder", **({"epic_key": epic} if epic else {})})["key"]
        assert made == key, made


def file_by_hand(w: World, s: dict):
    """What a person does on the board, once the record is there."""
    source, ext = s["source"], ext_of(w, s["source"], s["n"])
    if ext is None:
        return
    find = "select id, raw_status from items where source = ? and external_id = ?"
    if not (rows := w.board.rows(find, source, ext)):
        for which in SYNCS:
            if which.partition(":")[0] == source:
                w.sync(which)
        rows = w.board.rows(find, source, ext)
    if rows:
        path = f"{stage.BASE}/api/items/{rows[0]['id']}"
        if s["how"] == "task":
            w.board.send("POST", f"{path}/link", {"task_key": s["to"]}, "ui")
        else:
            w.board.send("POST", f"{path}/filing", {"filing": s["how"], **({"epic_key": s["to"]} if s["how"] == "epic" else {}),
                                                    **({"project_key": s["to"]} if s["how"] == "standalone" else {})}, "ui")


def play(b: stage.Stage, steps: list[dict], *, shaken: bool) -> tuple[dict, World]:
    """The board after the steps. `shaken`: with the runs, faults and late requests of the case; else every change is
    brought over at once by runs that all go well."""
    set_up(b)
    with tempfile.TemporaryDirectory(prefix="lb-shake-") as d:
        w = World(Path(d), b)
        try:
            for s in steps:
                b.advance(s.get("dt", 0))
                do, kw = s["do"], {k: v for k, v in s.items() if k not in ("do", "dt")}
                if do == "file":
                    file_by_hand(w, s)
                elif do == "wait":
                    pass
                elif do in QUIET_STEPS:
                    if shaken and do == "sync":
                        before = len(w.sent)
                        w.sync(**kw)
                        w.brought.append(any(json.loads(body)["items"] for _, body in w.sent[before:]))
                    elif shaken:
                        b.cron() if do == "cron" else getattr(w, do)(**kw)
                else:
                    getattr(w, do)(**kw)
                    if not shaken:
                        for which in TOUCHES[do.partition("_")[0]]:
                            w.sync(which)
            b.advance(60)
            w.quiet = len(w.runs)
            for _ in range(2):  # quiet: runs that all go well, past every wait, and the scheduled pass
                for which in SYNCS:
                    w.sync(which)
                b.advance(WAIT)
                b.cron()
            for which in SYNCS:
                w.sync(which)
            w.truth = truth(w)
            return look(b), w
        finally:
            w.close()


FIELDS = ("title", "status_category", "raw_status", "waiting_on", "blocked_reason", "owner", "url", "body", "next_step", "merged_at", "live_at",
          "wait_event", "named_key")


def look(b: stage.Stage) -> dict:
    """What the board holds, without the numbers that depend on who came first: a task is called by its seeded key, or by
    the records on it."""
    items = b.rows("select i.*, p.key as project, e.key as epic, t.key as task from items i left join projects p on p.id = i.project_id "
                   "left join epics e on e.id = i.epic_id left join tasks t on t.id = i.task_id")
    live = [i for i in items if i["raw_status"] != "moved"]
    on: dict = {}
    for i in live:
        on.setdefault(i["task"], []).append(f"{i['source']} {i['external_id']}")
    name = {k: k if k in TASKS or k is None else "task of " + ", ".join(sorted(v)) for k, v in on.items()}
    lines: dict = {}
    for r in b.rows("select item_id, ref, text from progress order by at, id"):
        lines.setdefault(r["item_id"], []).append([r["ref"], r["text"]])
    tasks = {}
    for t in b.rows("select t.*, e.key as epic from tasks t left join epics e on e.id = t.epic_id where merged_into is null"):
        tasks[name.get(t["key"], t["key"] if t["key"] in TASKS else EMPTY)] = {
            k: t[k] for k in ("goal", "description", "done_when", "epic", "waiting_on", "status")}
    columns = {}
    for p in ("DEMO", "SITE"):
        for lane in b.call("GET", f"/api/projects/{p}/tasks")["lanes"]:
            for col, rows in lane["tasks"].items():
                columns |= {t["key"]: col for t in rows}
    for key, col in columns.items():
        if (called := name.get(key, key if key in TASKS else EMPTY)) in tasks and tasks[called].get("column") in (None, "done", "canceled"):
            tasks[called]["column"] = col  # of several empty ones, one that is still open
    return {"items": {f"{i['source']} {i['external_id']}": {**{k: i[k] for k in FIELDS}, "filing": i["filing"], "project": i["project"], "epic": i["epic"],
                                                            "task": name[i["task"]], "lines": lines.get(i["id"], [])} for i in live}, "tasks": tasks,
            "auto": {f"{r['source']} {r['external_id']}" for r in b.rows("select i.source, i.external_id from events e join items i on i.id = e.subject_id "
                                                                          "where e.subject_type = 'item' and e.actor = 'auto-file'")},
            # Those it, or the filing reader, placed while they were new enough to wait for an issue.
            "early": {f"{r['source']} {r['external_id']}" for r in b.rows(
                "select i.source, i.external_id from events e join items i on i.id = e.subject_id where e.subject_type = 'item' "
                "and e.actor = 'auto-file' and e.kind = 'item.linked' and e.at - i.created_at < ?", known.WAIT)},
            # Records the filing reader placed, and those on the same task, which follow it.
            "read": {f"{r['source']} {r['external_id']}" for r in b.rows(
                "select i.source, i.external_id from filing_suggestions s left join items p on s.subject_type = 'item' and p.id = s.subject_id "
                "join items i on i.id = p.id or i.task_id = p.task_id or (s.subject_type = 'task' and i.task_id = s.subject_id) where s.by_reader = 1 and s.state in ('auto', 'undone', 'moved')")}
            | {r["key"] for r in b.rows("select t.key from filing_suggestions s join tasks t on t.id = s.subject_id where s.subject_type = 'task' "
                                        "and s.by_reader = 1 and s.state in ('auto', 'undone', 'moved')")},
            "arrived": {f"{i['source']} {i['external_id']}": i["created_at"] for i in live}}


# --- judging it

def fault(check, where, shows, should) -> dict:
    return {"check": check, "where": where, "shows": shows, "should": should}


ORCA_SHOWS = {"planned": "todo", "in_progress": "in_progress", "waiting": "in_progress", "needs_you": "blocked", "done": "done", "canceled": "canceled"}


def truth(w: World) -> dict:
    """record -> {status, lines} as the sources have it. `status` None: the clean run is the judge. Orca's texts can hold half of
    a character pair, and the board shows a replacement for it (docs/api.md, 'Broken characters')."""
    out = {}
    for n, x in w.items.items():
        lines = [[e["id"], whole(plain_line(e["data"]["text"]))] for e in x["events"]]
        out[f"orca {x['bot']}#{n}"] = {"status": ORCA_SHOWS[x["raw"]["status"]], "lines": [ln for ln in lines if ln[1]]}
    for n in w.cards:
        rows = w.kanban.execute("select 'comment', id, body from task_comments where task_id = ? union all select 'event', id, "
                                "json_extract(payload, '$.reason') from task_events where task_id = ? and kind = 'blocked' order by 2",
                                (card_id(n), card_id(n))).fetchall()
        lines = [[f"{kind}:{i}", plain_line(text)] for kind, i, text in rows]
        out[f"kanban {card_id(n)}"] = {"status": None, "lines": [ln for ln in lines if ln[1]]}
    return out | {f"github-issues {r}": {"status": None, "lines": None} for r in w.issues} | {f"github {r}": {"status": None, "lines": None} for r in w.prs}


def related(steps: list[dict], w: World) -> dict[str, set]:
    """record -> every task and epic key that it or anything tied to it ever named, or that a person gave it."""
    of: dict[str, set] = {}
    links: dict[str, set] = {}

    def tie(a, b):
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set()).add(a)
    for s in steps:
        kind = s["do"].partition("_")[0]
        if s["do"] in QUIET_STEPS:
            continue
        me = (f"{s['source']} {s['n']}" if kind == "file" else
              f"orca {s['n']}" if kind == "orca" else f"kanban {s['n']}" if kind == "card" else f"{'github-issues' if kind == 'issue' else 'github'} {s['ref']}")
        said = json.dumps([v for k, v in s.items() if k in ("title", "body", "description", "links", "to")], ensure_ascii=False)
        of.setdefault(me, set()).update(KEY.findall(said))
        repo = me.partition(" ")[2].partition("#")[0]
        for num in re.findall(r"(?:Closes|Part of) #(\d+)", said):
            for r in ([repo] if "/" in repo else ["acme/app", "acme/site"]):
                tie(me, f"github-issues {r}#{num}")
        for kind_, ref in s.get("links", ()):
            tie(me, f"{'github-issues' if kind_ == 'issue' else 'github' if kind_ == 'pr' else 'key'} {ref}")
        for ref in s.get("closed_by", ()):
            tie(me, f"github {ref}")
        if str(s.get("branch", "")).startswith("wt/"):
            tie(me, f"kanban {int(s['branch'][5:], 16)}")
    # Records a person or a key put on the same task are tied through it, so the key itself is a tie too.
    for me, keys in list(of.items()):
        for k in keys:
            tie(me, f"key {k}")
    out = {}
    for me in of:
        seen, todo = set(), [me]
        while todo:
            if (x := todo.pop()) not in seen:
                seen.add(x)
                todo += links.get(x, ())
        out[me] = set().union(*(of.get(x, set()) for x in seen), {x[4:] for x in seen if x.startswith("key ")})
    return out


def first_key(steps: list[dict], me: str, keys: set) -> str | None:
    """The one key a record is sure to be filed by: at the start of its only title, when nothing tied to it names another."""
    mine = [s for s in steps if s["do"] not in QUIET_STEPS and
            me == (f"orca {s.get('n')}" if s["do"].startswith("orca") else f"kanban {s.get('n')}" if s["do"].startswith("card") else
                   f"github-issues {s.get('ref')}" if s["do"].startswith("issue") else f"github {s.get('ref')}" if s["do"].startswith("pr") else
                   f"{s.get('source')} {s.get('n')}")]
    if any(s["do"] == "file" for s in mine) or sum("title" in s for s in mine) != 1:
        return None
    m = re.match(r"\[((?:DEMO|SITE)-E?\d+)\] *\S", next(s["title"] for s in mine if "title" in s))
    return m[1] if m and keys == {m[1]} and (m[1] in TASKS or m[1] in EPICS and m[1] != "DEMO-E3") else None


def pairs(steps: list[dict], ties: dict) -> dict[int, str]:
    """Orca item -> the one issue it links, where that is all there is to it: no other item links the issue, nobody filed
    either by hand, the links never changed and at most one key is named. Such a pair is one task, whichever arrives first."""
    links: dict[int, list] = {}
    for s in steps:
        if s["do"] in ("orca_new", "orca_link"):
            links.setdefault(s["n"], []).extend([s["do"], *(ref for kind, ref in s.get("links", ()) if kind == "issue")])
    count = Counter(r for v in links.values() for r in set(v))
    odd = {s["n"] for s in steps if s["do"] == "file"}
    # A key of its own goes before the issue it links (docs/api.md, the order of linking).
    odd |= {s["n"] for s in steps if s["do"].startswith("orca") and KEY.search(json.dumps([s.get("title"), s.get("description"), s.get("links")]))}
    return {n: v[1] for n, v in links.items() if len(v) == 2 and v[0] == "orca_new" and count[v[1]] == 1 and not odd & {n, v[1]}
            and len(ties[f"orca {n}"]) <= 1}


def judge(steps, got: dict, w: World) -> list[dict]:
    out = []
    items, src = got["items"], w.truth
    for me in sorted(items.keys() - src.keys()):
        out.append(fault("record.extra", me, items[me]["status_category"], "no such record"))
    ties = related(steps, w)
    refused = {}
    for which, _, code, said in w.runs[w.quiet:]:
        if (code != 0 or '"skipped"' in said) and which.partition(":")[0] not in refused:
            refused[which.partition(":")[0]] = fault("sync.refused", which, said, "a run that goes well")
    out += refused.values()
    for me, t in src.items():
        i = items.get(me)
        if me.partition(" ")[0] in refused:
            continue  # what is missing after that comes from it
        if i is None:
            out.append(fault("record.missing", me, None, "on the board"))
            continue
        if t["status"] and i["status_category"] != t["status"]:
            out.append(fault("record.status", me, i["status_category"], t["status"]))
        if t["lines"] is not None and i["task"] and i["filing"] != "ignored" and i["lines"] != t["lines"]:
            have, want = Counter(r for r, _ in i["lines"]), [r for r, _ in t["lines"]]
            lost = [r for r in want if r not in have]
            what = "missing" if lost else "extra" if len(i["lines"]) > len(want) else "order" if set(have) == set(want) and [
                r for r, _ in i["lines"]] != want else "text"
            out.append(fault(f"lines.{what}", me, i["lines"], t["lines"]))
        source, _, ext = me.partition(" ")
        plain = f"{source} {ext.rpartition('#')[2]}" if source == "orca" else f"kanban {int(ext[2:], 16)}" if source == "kanban" else me
        keys = ties.get(plain, set())
        epics = {TASKS.get(k, k) for k in keys}
        if i["task"] in TASKS and i["task"] not in keys:
            out.append(fault("filing.wrong_task", me, i["task"], f"one of {sorted(keys)}, or none"))
        if i["epic"] and i["epic"] not in epics:
            out.append(fault("filing.wrong_epic", me, i["epic"], f"one of {sorted(e for e in epics if e)}, or none"))
        if key := first_key(steps, plain, keys):
            if key in TASKS and i["task"] != key or key in EPICS and i["epic"] != key:
                out.append(fault("filing.not_by_key", me, [i["task"], i["epic"]], key))
    if (t := got["tasks"].get(EMPTY)) and t.get("column") not in (None, "done", "canceled"):
        out.append(fault("task.empty", "task the board made for a record that was filed elsewhere since",
                         f"in {t['column']}, waiting on {t['waiting_on']}, with no work on it", "not on the board"))
    for n, ref in pairs(steps, ties).items():
        a = items.get(f"orca {w.items[n]['bot']}#{n}") if n in w.items else None
        if a and f"orca {w.items[n]['bot']}#{n}" in got["early"]:
            out.append(fault("pair.early", f"orca {w.items[n]['bot']}#{n}", a["task"], f"left alone for 45 minutes, for its issue {ref}"))
        c = items.get(f"github-issues {ref}")
        if a and c and a["project"] and a["task"] and c["task"] and a["task"] != c["task"]:
            out.append(fault("pair.split", f"orca {w.items[n]['bot']}#{n} and its issue {ref}", [a["task"], c["task"]], "one task"))
    return out


def differs(got: dict, want: dict) -> list[dict]:
    out = []
    for kind in ("items", "tasks"):
        for me in sorted(want[kind].keys() | got[kind].keys()):
            a, c = got[kind].get(me), want[kind].get(me)
            if me == EMPTY:
                continue  # judge() has its own check for it
            if a is None or c is None:
                if kind == "tasks":
                    out.append(fault("state.tasks", me, "there" if a else "not there", "there" if c else "not there"))
                continue
            out += [fault(f"state.{kind[:-1]}.{k}", me, a.get(k), c.get(k)) for k in c
                    if k != "lines" and a.get(k) != c.get(k)]
    return out


def value(board: dict, f: dict):
    kind, _, field = f["check"].removeprefix("state.").partition(".")
    if kind == "tasks":
        return "there" if f["where"] in board["tasks"] else "not there"
    return board[f"{kind}s"].get(f["where"], {}).get(field)


def calmer(steps: list[dict], brought: list[bool]) -> list[list[dict]]:
    """The same runs with nothing going wrong: every run whole, or only those that brought the board something. What is taken
    out leaves its waiting time behind."""
    def wait(s):
        return {"do": "wait", "dt": s.get("dt", 0)}
    out, n = [], iter(brought)
    came = {id(s): next(n) for s in steps if s["do"] == "sync"}
    for keep in (lambda s: True, lambda s: came[id(s)], lambda s: not s.get("fault")):
        case = [wait(s) if s["do"] == "late" or s["do"] == "sync" and not keep(s) else {**s, "fault": None} if s["do"] == "sync" else s for s in steps]
        if case not in out:
            out.append(case)
    return out


def run(b: stage.Stage, steps: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Every way in which the shaken board is wrong, and what known.py explains. A difference with the clean run is `order.*`
    when the same runs with nothing going wrong show it too: it comes from which source was read first."""
    got, w = play(b, steps, shaken=True)
    out = judge(steps, got, w)
    clean, _ = play(b, steps, shaken=False)
    if diff := differs(got, clean):
        boards = [play(b, c, shaken=True)[0] for c in calmer(steps, w.brought)]
        for f in diff:
            if any(value(o, f) == f["shows"] for o in boards):
                f["check"] = f["check"].replace("state.", "order.")
        out += diff
    facts = {"arrived": got["arrived"],
             "auto": got["auto"], "read": got["read"],
             "issues": {f"orca {x['bot']}#{n}": set(refs_of(x["raw"])) for n, x in w.items.items()},
             # A task made from a record that was then canceled is on no column at all.
             "closed": {k: t.get("column") in ("done", "canceled", None) for k, t in got["tasks"].items()}}
    return known.split(out, steps, facts)
