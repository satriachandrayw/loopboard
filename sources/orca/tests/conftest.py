import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kit"))

import fake_orca  # noqa: E402
import settings  # noqa: E402
from cli import Orca  # noqa: E402
from items import Reader  # noqa: E402
from memory import Memory  # noqa: E402

REPOS = {"acme/app": "DEMO", "acme/site": "SITE"}


class Here:
    def __init__(self, tmp: Path):
        self.w = fake_orca.make(tmp / "orca")
        self.w.bot("helper")
        self.w.bot("second")
        self.config = tmp / "orca.toml"
        self.write()
        self.now = int(time.time())

    def write(self, **more) -> None:
        self.config.write_text(f'[loopboard]\nurl = "https://board.test"\n[general]\nhuman = "sam"\n[orca]\ncli = {json.dumps(str(self.w.program))}\nbots_dir = {json.dumps(str(self.w.bots))}\n'
                               'memory = "memory.json"\n' + "".join(f"{k} = {json.dumps(v)}\n" for k, v in more.items())
                               + "[orca.repos]\n" + "".join(f'"{r}" = "{k}"\n' for r, k in REPOS.items()))

    @property
    def s(self) -> dict:
        return settings.read(self.config)

    @property
    def orca(self) -> Orca:
        return Orca(self.s["cli"], self.s["say"])

    def read(self, *, later: int = 0, keep: bool = True):
        """One read; with `keep` it is remembered as if the gateway had taken all of it."""
        m = Memory(self.s["memory"])
        found = Reader(self.orca, self.s, m, now=self.now + later).read()
        if keep:
            m.items, m.life, m.records, m.names = found.states, found.life, found.by_bot, found.names
            m.save()
        return found

    def record(self, rid: str, **k) -> dict:
        return next(r for r in self.read(**k).records if r["id"] == rid)


@pytest.fixture
def here(tmp_path):
    return Here(tmp_path)
