"""What compare.py must know about Orca: how both sides read the same answers, and how each is started.

The old script runs once for each bot, each with a config of its own; the connector reads all bots in one run. Both private boards start
with what the live one has, so the connector has to go on with the records there, as it will on the day of the switch."""
import json
import os
import shlex
import shutil
import tomllib
from pathlib import Path

from . import recorded

GOOD_LEG = "one leg of the old script was good"  # every bot reports as the one source, so a bot that fails last hides the others
SEEDED = "seeded"  # the state of a record that nobody has sent here yet
_ARG = r"[^\x00]{1,200}"
READS = [rf"bot\x00item\x00list\x00--bot\x00{_ARG}\x00--all\x00--json\x00--limit\x00100(\x00--cursor\x00{_ARG})?", rf"bot\x00item\x00show\x00[0-9]+(\x00--after\x00{_ARG})?\x00--json", r"bot\x00list\x00--json",
         r"repo\x00list\x00--json", r"automations\x00list\x00--json", rf"orchestration\x00worker-show\x00--dispatch\x00{_ARG}\x00--json"]


def _toml(v) -> str:
    if isinstance(v, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {_toml(x)}" for k, x in v.items()) + "}"
    return "[" + ", ".join(map(_toml, v)) + "]" if isinstance(v, list) else json.dumps(v, ensure_ascii=False)


def _config(path: Path, to: Path, **orca) -> dict:
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    for section, key in (("orca", "repos_from"), ("general", "routing_file")):
        if cfg.get(section, {}).get(key):
            cfg[section][key] = str(path.parent / Path(cfg[section][key]).expanduser())
    cfg.setdefault("orca", {}).update(orca)
    to.write_text("".join(f"{json.dumps(k)} = {_toml(v)}\n" for k, v in cfg.items()), encoding="utf-8")
    return cfg


def freeze(s: dict, folder: Path) -> None:
    config, state = Path(s["config"]).expanduser(), Path(s["state"])
    said = tomllib.loads(config.read_text(encoding="utf-8"))["orca"]
    program = recorded.program(folder, str(Path(said.get("cli", "orca")).expanduser()) if "/" in said.get("cli", "orca") else shutil.which(said.get("cli", "orca")), READS)
    bots = Path(said.get("bots_dir", "~/.orca/bots")).expanduser()
    for f in sorted(bots.glob("*/bot.json")):
        (folder / "bots" / f.parent.name).mkdir(parents=True)
        try:
            shutil.copy2(f, folder / "bots" / f.parent.name)
        except OSError:
            (folder / "bots" / f.parent.name / "bot.json").touch()  # it can't be read in the copy either
    _config(config, folder / "new.toml", cli=str(program), bots_dir=str(folder / "bots"), memory=str(state / "new-memory.json"))
    pattern = Path(s["old_configs"]).expanduser()
    for f in sorted(pattern.parent.glob(pattern.name)):
        cfg = _config(f, folder / f"old-{f.name}", cli=str(program), cache=str(state / f"old-{f.stem}.json"))
        cfg["loopboard"] = cfg.get("loopboard", {}) | {"token_env": "OLD_KEY"}
        (folder / f"old-{f.name}").write_text("".join(f"{json.dumps(k)} = {_toml(v)}\n" for k, v in cfg.items()), encoding="utf-8")


def old(s: dict, folder: Path, address: str, key: str) -> tuple[list[str], dict]:
    """Each bot after the other, as the job does. A task's page is under the live board's address, so only where it posts changes.
    Twice: it reads the comments of an item without a project only in the run after the one in which the board said that it has a task."""
    script = ["good=0"]
    for f in sorted(folder.glob("old-*.toml")) * 2:
        script.append(f"python3 {shlex.quote(str(Path(__file__).with_name('old_orca.py')))} {shlex.quote(str(f))} {shlex.quote(address)} && good=1")
    script.append(f"[ $good = 1 ] && echo {shlex.quote(GOOD_LEG)}; exit 0")
    return ["bash", "-c", "\n".join(script)], {"PYTHONPATH": str(Path(s["old_code"]).expanduser()), "OLD_KEY": key, "LOOPBOARD_EVERY_MINUTES": "5"}


def new(s: dict, folder: Path) -> list[str]:
    return ["--config", str(folder / "new.toml")]


# --- what both private boards start with ---

_ITEM = ("id, source, external_id, record_kind, project_id, epic_id, filing, title, url, status_category, {raw} as raw_status, owner, waiting_on, last_activity_at, merged_at, "
         "live_at, task_id, beat_at, beat_note, beat_idle, branch, issue_ref, {text} created_at, updated_at")
TABLES = {
    "epics": "select id, project_id, seq, key, title, goal, manual_column, board_column, stage, created_at, updated_at, last_activity_at from epics",
    "tasks": "select id, project_id, epic_id, seq, key, type, summary, '' as description, done_when, refs, owner, reporter, waiting_on, status, merged_into, origin_item_id, "
             "created_at, updated_at, last_activity_at from tasks",
    "items": "select " + _ITEM.format(raw=f"case when source = 'orca' then '{SEEDED}' else raw_status end", text="case when source = 'orca' then body end as body, "
                                      "case when source = 'orca' then done_means end as done_means,") + " from items",
    "decisions": "select id, project_id, task_id, epic_id, reply_code, question, options, status, link_how, source, external_id, asked_kind, asked_ref, seq, created_at, updated_at, "
                 "status_at from decisions",
}
PART = 1000


def seed(live) -> dict[str, list[dict]]:
    out = {}
    for table, sql in TABLES.items():
        rows, last = [], 0
        while True:
            part = live("seed", f"{sql} where id > {last} order by id limit {PART}")
            rows += part
            if len(part) < PART:
                break
            last = part[-1]["id"]
        out[table] = rows
    ids = {r["id"] for r in out["items"]}
    for t in out["tasks"]:
        t["origin_item_id"] = t["origin_item_id"] if t["origin_item_id"] in ids else None
    return out


# --- what a difference means ---

def cause(d, old: dict | None, new: dict | None) -> str | None:
    if d.field in ("lines", "newest_line") and old and new and old["filing"] == "unfiled" and (old["lines"] or 0) <= (new["lines"] or 0):
        return "an item without a task: the old script holds its comments back until somebody files it, the connector sends them"
    return None


def at_switch(d, before: dict | None, after: dict | None) -> str | None:
    """What only the live board can show, never the private ones, where both sides read everything from the start."""
    if d.field in ("lines", "newest_line") and before and after and after["status"] in ("done", "canceled") and (before["lines"] or 0) < (after["lines"] or 0) \
            and int((before["newest_line"] or "0").split()[0]) <= int((after["newest_line"] or "0").split()[0]):
        return "older comments of closed work, from before the old script read comments or while it held them back"
    return None


def live_counts(d, old: dict | None) -> bool:
    """Only what Orca itself says of a record both boards were sent. Tasks, links and older lines come from elsewhere too."""
    return d.field in ("title", "status", "status_at_source", "waits_on", "blocked_reason", "owner", "next_step", "text", "done_when", "last_activity_at") \
        and (old or {}).get("status_at_source") != SEEDED or d.sort == "record" and d.old is None
