"""A made-up wiki, the old script and the connector, two boards and a gateway. The code of each is the real one."""
import json
import subprocess
import sys
import time
from pathlib import Path

import boards
import pytest
from move import Move

ROOT = Path(__file__).resolve().parents[2]
CONNECTOR = ROOT / "sources" / "wiki" / "connector"
NAMES = {"Acme": "ACME", "Big Shop": "SHOP", "Card": "CARD", "Desk": "DESK", "East": "EAST"}


def write(root: Path, name: str, words: str = "first") -> None:
    (root / "projects").mkdir(parents=True, exist_ok=True)
    (root / "topics").mkdir(exist_ok=True)
    (root / "projects" / f"{name}.md").write_text(f"# {name}\n\n{name} **is** {words}, see [[{name} - Sales|sales]].\n\n## Topics\n- [[{name} - Sales]]\n- [[{name} - Law]]: rules\n")
    (root / "topics" / f"{name} - Sales.md").write_text(f"# S\n\n## What it is\nHow {name} sells, e.g. here. More.\n")


@pytest.fixture
def wiki(tmp_path):
    root = tmp_path / "wiki"
    for n in NAMES:
        write(root, n)
    (tmp_path / "wiki.toml").write_text('[loopboard]\nurl = "{address}"\ntoken_env = "OLD_KEY"\n[wiki]\npath = "wiki"\n[wiki.projects]\n'
                                        + "".join(f"{json.dumps(n)} = {json.dumps(k)}\n" for n, k in NAMES.items()))
    return root


PROJECTS = [{"id": n, "key": k, "name": name, "created_at": 1} for n, (name, k) in enumerate(NAMES.items(), 1)]


class Here:
    """The one board people see, its gateway, and the job that runs the old script or the connector, by the flag."""

    def __init__(self, tmp: Path):
        self.tmp, self.said, self.slept, self.connected, self.on_run = tmp, [], 0, True, None
        self.live = boards.Board(tmp / "board.db", "wiki", PROJECTS)
        self.gate = boards.Gateway(tmp / "gateway.db", self.live, json.loads((CONNECTOR / "connector.json").read_text()))
        (tmp / "live.toml").write_text((tmp / "wiki.toml").read_text().replace("{address}", self.live.server.url))
        self.s = {"source": "wiki", "flag": str(tmp / "moved" / "wiki"), "lock": str(tmp / "locks" / "wiki")}

    # what move.py asks of the world
    def board(self, sql):
        return self.live.db.rows(sql)

    def gateway(self, sql):
        self.settle()
        return self.gate.db.rows(sql)

    def settle(self):
        if self.connected:
            self.gate.settle()

    def warm(self):
        return None

    def sleep(self, seconds):
        self.slept += seconds
        time.sleep(seconds if seconds <= 1 else 0)

    def run(self):
        if self.on_run:
            self.on_run(self)
        return (self.new if Path(self.s["flag"]).exists() else self.old)()

    # the two
    def old(self):
        r = subprocess.run([sys.executable, "-m", "loopboard_connectors.cli", "sync", "wiki", "--config", str(self.tmp / "live.toml")], capture_output=True, text=True,
                           env={"PYTHONPATH": str(ROOT / "connectors" / "src"), "OLD_KEY": self.live.key, "LOOPBOARD_EVERY_MINUTES": "15"})
        return None if r.returncode == 0 else " ".join(r.stdout.split())

    def new(self):
        r = subprocess.run([sys.executable, "-I", str(CONNECTOR), "--config", str(self.tmp / "live.toml")], capture_output=True, text=True,
                           env={"LOOPBOARD_ADDRESS": self.gate.server.url, "LOOPBOARD_KEY": self.gate.key})
        self.settle()
        return None if r.returncode == 0 else r.stdout + r.stderr

    def move(self, way):
        with Move(self.s, self, say=self.said.append) as m:
            return getattr(m, way)()

    @property
    def records(self):
        return self.live.shown()["records"]

    @property
    def via(self):
        return {r["key"]: r["record"] for r in self.live.db.rows("select p.key, c.record from project_contexts c join projects p on p.id = c.project_id")}

    def close(self):
        for x in (self.live, self.gate):
            x.server.close()


@pytest.fixture
def here(tmp_path, wiki):
    h = Here(tmp_path)
    yield h
    h.close()

