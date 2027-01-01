"""What the connector remembers between runs, in one file: how far it read each item, the sign of life it sent last, and the
records of each bot. If it is lost, every item is read again from its start and nothing is lost or doubled on the board."""
import json
import os
from pathlib import Path

VERSION = 1


class Memory:
    def __init__(self, path: Path):
        self.path = path
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) and d.get("version") == VERSION else {}
        self.repos: dict = d.get("repos", {})      # an agent's run -> the repo it runs in, or null
        self.items: dict = d.get("items", {})      # item number -> its history's state (history.py)
        self.life: dict = d.get("life", {})        # a run's id -> {"sent", "seen"}: seconds since 1970
        self.records: dict = d.get("records", {})  # bot -> the ids of its records at its last good read
        self.replies: dict = d.get("replies", {})  # a command that arrived -> what its item looked like when its reply was last looked for
        self.names: dict = d.get("names", {})      # bot -> its name in Orca at its last good read
        self.before: list | None = d.get("before")  # the bots there were at the start: the names the board may have from the old script

    def save(self) -> None:
        text = json.dumps({"version": VERSION, "repos": self.repos, "items": self.items, "life": self.life, "records": self.records, "replies": self.replies, "names": self.names, "before": self.before},
                          ensure_ascii=False, sort_keys=True)
        try:
            if self.path.read_text(encoding="utf-8") == text:
                return
        except (OSError, ValueError):
            pass
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_name(self.path.name + ".new")
        new.write_text(text, encoding="utf-8")
        new.chmod(0o600)
        os.replace(new, self.path)
