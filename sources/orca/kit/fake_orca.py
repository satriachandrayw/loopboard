"""A made-up Orca: the command line the connector and the old script read, on a folder with `world.json` and `bots/`.

Its answers have the form that connectors/tests/fixtures/orca has recorded. What it assumes beyond that is in ../README.md.
`make(folder)` starts one and returns it; the program it makes is `<folder>/orca`."""
import fcntl
import json
import os
import sys
import time
from pathlib import Path

PAGE, EVENTS = 100, 50


class World:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.file, self.bots, self.program = self.folder / "world.json", self.folder / "bots", self.folder / "orca"

    def read(self) -> dict:
        return json.loads(self.file.read_text())

    def change(self, work):
        """One change at a time, also between processes."""
        with (self.folder / "lock").open("w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            w = self.read() if self.file.exists() else {"items": {}, "events": {}, "repos": [], "workers": {}, "automations": [], "faults": {}, "said": []}
            out = work(w)
            new = self.file.with_name(f"world.{os.getpid()}.new")
            new.write_text(json.dumps(w, ensure_ascii=False))
            os.replace(new, self.file)
            return out

    def bot(self, folder: str, name: str | None = None) -> None:
        (self.bots / folder).mkdir(parents=True, exist_ok=True)
        (self.bots / folder / "bot.json").write_text(json.dumps({"id": f"id-{folder}", "name": name or folder.capitalize()}))

    def item(self, number: int, bot: str | None = None, **more) -> None:
        """Make an item, or change one. Something happened on it, so its activity moves, unless `lastActivityAt` says otherwise."""
        def work(w):
            now = int(time.time() * 1000)
            old = w["items"].get(str(number)) or {
                "uid": f"u-{number}", "number": number, "title": f"Item {number}", "description": "", "doneMeans": None, "status": "in_progress", "question": None, "wait": None,
                "links": [], "createdAt": now - 600_000, "closedAt": None}
            w["items"][str(number)] = {**old, "lastActivityAt": now, "updatedAt": now, **({"bot": bot} if bot else {}), **more}
            w["events"].setdefault(str(number), [])
        self.change(work)

    def event(self, number: int, kind: str = "commented", actor: str = "bot", at: int | None = None, chat: str = "c-main", **data) -> str:
        def work(w):
            n = w["last"] = w.get("last", 0) + 1
            when = at or int(time.time() * 1000)
            who = {"kind": "owner"} if actor == "owner" else {"kind": "bot", "botId": "b", "chatId": chat}
            w["events"].setdefault(str(number), []).append({"id": f"e{n}", "kind": kind, "actor": who, "data": data, "at": when})
            if str(number) in w["items"]:
                w["items"][str(number)]["lastActivityAt"] = max(when, w["items"][str(number)].get("lastActivityAt") or 0)
            return f"e{n}"
        return self.change(work)

    def faults(self, **now) -> None:
        self.change(lambda w: w.update(faults={k: v for k, v in now.items() if v}))

    def times(self, command: str) -> int:
        """How many comments carry this command."""
        return sum((e["data"].get("text") or "").rstrip().endswith(f"[loopboard {command}]") for es in self.read()["events"].values() for e in es)


def make(folder: Path) -> World:
    w = World(folder)
    w.folder.mkdir(parents=True, exist_ok=True)
    w.bots.mkdir(exist_ok=True)
    w.change(lambda _: None)
    w.program.write_text(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(Path(__file__).parent)!r})\nimport fake_orca\nsys.exit(fake_orca.main({str(folder)!r}, sys.argv[1:]))\n")
    w.program.chmod(0o755)
    return w


def _ago(at_ms: int) -> str:
    s = max(0, time.time() - at_ms / 1000)
    return "just now" if s < 60 else f"{int(s // 60)}m ago" if s < 3600 else f"{int(s // 3600)}h ago" if s < 86400 else f"{int(s // 86400)}d ago"


def main(folder: str, args: list[str]) -> int:
    world = World(Path(folder))
    w, opt = world.read(), lambda name: args[args.index(name) + 1] if name in args else None  # noqa: E731
    faults = w["faults"]

    def answer(result) -> int:
        print(json.dumps({"id": "r", "ok": True, "result": result}, ensure_ascii=False))
        return 0

    def refuse(code: str) -> int:
        print(json.dumps({"id": "r", "ok": False, "error": {"code": code}}))
        return 1
    world.change(lambda x: x["said"].append(" ".join(args)[:200]))
    if faults.get("down"):
        return refuse("runtime_unavailable")
    if args[:3] == ["bot", "item", "list"]:
        name = opt("--bot")
        if name in faults.get("bots", ()):
            return refuse("runtime_unavailable")
        mine = [{k: v for k, v in i.items() if k != "bot"} | ({"owner": {"name": name}} if "owner" not in i else {}) for _, i in sorted(w["items"].items(), key=lambda x: int(x[0])) if i.get("bot") == name]
        at = int(opt("--cursor") or 0)
        return answer({"botName": name, "items": mine[at:at + PAGE], "nextCursor": str(at + PAGE) if at + PAGE < len(mine) else None})
    if args[:3] == ["bot", "item", "show"]:
        n, after = args[3], opt("--after")
        if n not in w["events"]:
            return refuse("item_not_found")
        if int(n) in faults.get("show", ()):
            return refuse("runtime_unavailable")
        rows = [e for e in w["events"][n] if not after or int(e["id"][1:]) > int(after[1:])]
        return answer({"item": {"number": int(n)}, "events": rows[:EVENTS], "nextCursor": rows[EVENTS - 1]["id"] if len(rows) > EVENTS else None})
    if args[:3] == ["bot", "item", "comment"]:
        how, n = faults.get("say"), args[3]
        text = Path(opt("--body-file")).read_text()
        if how == "refuse":
            return refuse("runtime_unavailable")
        if n not in w["items"]:
            return refuse("item_not_found")
        if how == "nothing":  # it stops, and nothing was written
            os.kill(os.getpid(), 9)
        e = world.event(int(n), actor="owner", text=text)
        if how == "lost":  # it is there, and the answer never came
            os.kill(os.getpid(), 9)
        return answer({"event": {"id": e}})
    if args[:2] == ["bot", "list"]:
        names = []
        for f in sorted(world.bots.glob("*/bot.json")):
            try:
                names.append({"name": json.loads(f.read_text())["name"]})
            except ValueError:
                pass
        return answer({"bots": names + [{"name": n} for n in w.get("only_listed", ())]})
    if args[:2] == ["repo", "list"]:
        return answer({"repos": w["repos"]})
    if args[:2] == ["automations", "list"]:
        return refuse("runtime_unavailable") if faults.get("automations") else answer({"automations": w["automations"]})
    if args[:2] == ["orchestration", "worker-show"]:
        d = w["workers"].get(opt("--dispatch"))
        if d is None:
            return refuse("dispatch_not_found")
        if opt("--dispatch") in faults.get("workers", ()):
            return refuse("runtime_unavailable")
        return answer({"dispatchId": opt("--dispatch"), **{k: v for k, v in d.items() if k != "seen"}, **({"lastActivity": _ago(d["seen"])} if "seen" in d else {})})
    print("unknown command", file=sys.stderr)
    return 2
