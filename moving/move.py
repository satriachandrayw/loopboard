"""Moves a source from its old script to its connector on the gateway, and back. Each way is one command.

    python move.py switch --settings wiki.toml
    python move.py back   --settings wiki.toml
    python move.py status --settings wiki.toml

One file (`flag`) says which of the two runs: there is a flag, the connector; there is none, the old script. The job that runs
the source every few minutes looks at it, under a lock (`lock`). This program holds the same lock from start to end, so neither
of the two can run in between, and they can never run at the same time.

`switch` runs the old script a last time, turns the flag, runs the connector, and compares the board before and after. If
anything is missing, different or not taken over, it goes back by itself.
`back` first closes the gateway for the source and empties what is on its way, and only then lets the old script run. So no
older message can arrive after it. Both can be started again at any point if they were stopped halfway."""
import argparse
import fcntl
import importlib
import json
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import shown

WAIT, EVERY = 240, 5  # seconds without any progress of the messages on their way to the board
DRAIN = 90  # the gateway passes on what is left once a minute
IN_FLIGHT = 60  # a call from the gateway to the board ends within 40 seconds
RUN_TIMEOUT = 900
TRIES = 4
LEFT = "select count(*) as n from messages where source = '{s}' and state = 'waiting'"
STATE = "select switched_on, (" + LEFT + ") as waiting, (select count(*) from messages where source = '{s}' and state = 'aside') as aside, " \
        "(select coalesce(sum(json_array_length(ids)), 0) from holds where source = '{s}') as held, " \
        "(select count(*) from commands where source = '{s}' and (status = 'waiting' or status = 'unsure' and expires > unixepoch() * 1000 or told < rev)) as commands, " \
        "(select count(*) from commands where source = '{s}' and status = 'unsure' and expires <= unixepoch() * 1000) as never_known, " \
        "(select count(*) from commands where source = '{s}' and status = 'delivered' and kind != 'answer') as unanswered from sources where source = '{s}'"


class Stop(Exception):
    """It could not go on, and why."""


class World:
    """The live board, gateway and job, as the settings name them."""

    def __init__(self, s: dict):
        self.s = s

    def _sql(self, which: str, sql: str) -> list[dict]:
        """Each statement of this program can be sent twice without harm, so one that got no answer is."""
        argv, why = [_home(a).replace("{sql}", " ".join(sql.split())) for a in self.s[which]], ""
        for n in range(TRIES):
            try:
                r = subprocess.run(argv, capture_output=True, text=True, timeout=120)
                if r.returncode == 0:
                    return json.loads(r.stdout[r.stdout.index("["):])[0]["results"]
                why = r.stdout + r.stderr
            except (subprocess.TimeoutExpired, ValueError, LookupError, TypeError) as e:
                why = type(e).__name__
            if "no such column" in why:
                raise Stop(f"{which}: the database there is older than this program: {re.search('no such column[^\"]*?(?= at |$)', why)[0]}")
            self.sleep(5 * (n + 1))
        said = re.search(r'"(?:text|message)": "([^"]+)"', why)
        raise Stop(f"{which} did not answer: {said[1] if said else ' '.join(why.split())[-200:]}")

    def board(self, sql: str) -> list[dict]:
        return self._sql("board_sql", sql)

    def gateway(self, sql: str) -> list[dict]:
        return self._sql("gateway_sql", sql)

    def run(self) -> str | None:
        """One run of the source, by whichever of the two the flag names. Returns what went wrong."""
        try:
            r = subprocess.run([_home(a) for a in self.s["run"]], capture_output=True, text=True, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            return "it did not end in time"
        except OSError as e:
            return f"it could not be started: {e.strerror}"
        return None if r.returncode == 0 else " ".join((r.stdout + r.stderr).split())[-300:] or f"exit code {r.returncode}"

    def warm(self) -> str | None:
        """Let the connector read its source and send nothing, so that its first real run is short. Returns what went wrong."""
        if "warm" not in self.s:
            return None
        try:
            r = subprocess.run([_home(a) for a in self.s["warm"]], capture_output=True, text=True, timeout=RUN_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            return type(e).__name__
        return None if r.returncode == 0 else " ".join((r.stdout + r.stderr).split())[-300:] or f"exit code {r.returncode}"

    sleep = staticmethod(time.sleep)


def _home(a: str) -> str:
    return str(Path(a).expanduser()) if a.startswith("~") else a


class Move:
    def __init__(self, s: dict, world, say=print):
        self.s, self.world, self.say, self.source = s, world, say, s["source"]
        self.flag, self.lock = Path(s["flag"]).expanduser(), Path(s["lock"]).expanduser()

    def __enter__(self):
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        self.flag.parent.mkdir(parents=True, exist_ok=True)
        self._held = self.lock.open("w")
        for _ in range(RUN_TIMEOUT // EVERY):
            try:
                fcntl.flock(self._held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                self.world.sleep(EVERY)
        raise Stop("a run of this source has been going for 15 minutes. Nothing was changed")

    def __exit__(self, *a):
        self._held.close()

    # --- reading ---

    def shown(self) -> dict:
        return shown.read(self.world.board(shown.sql(self.source, via=True)))

    def at_gateway(self) -> dict:
        rows = self.world.gateway(STATE.format(s=self.source))
        if not rows:
            raise Stop("the gateway does not know this source. Nothing was changed")
        return rows[0]

    def _run(self, who: str, via: bool) -> str | None:
        """One run, until the board has its report. Returns what is wrong."""
        self.world.sleep(1)  # the board counts in seconds: a report from now on has a later time than the last one
        last = self.shown()["run"].get("last_heard_at") or 0
        if wrong := self.world.run():
            return f"{who} failed: {wrong}"
        # The first run of a connector hands over every record. A thousand of them take many minutes, so what counts is that they get fewer.
        idle, least = 0, None
        while idle < WAIT // EVERY:
            run, waiting = self.shown()["run"], self.at_gateway()["waiting"] if via else 0
            if run and run["last_heard_at"] > last and bool(run["via_gateway"]) == via and not waiting:
                return None if run["outcome"] == "good" else f"the run of {who} was not good: {run['outcome']} {run['reason'] or run['skipped']}"
            idle, least = (0, waiting) if least is None or waiting < least else (idle + 1, least)
            self.world.sleep(EVERY)
        return f"the board has no report of {who}, and for {WAIT // 60} minutes nothing more arrived" + (f" ({least} messages still wait)" if least else "")

    def in_old_queue(self) -> int:
        """His messages that wait in the board's own queue for the old way of bringing them (`queue` in the settings)."""
        if not (queue := self.s.get("queue")):
            return 0
        if not shown.NAME.fullmatch(queue):
            raise Stop("`queue` in the settings is no name. Nothing was changed")
        return self.world.board(f"select count(*) as n from runner_messages where runner = '{queue}' and delivered_at is null and acted_at is null and not_sent_at is null")[0]["n"]

    def _known(self, d, before: dict, after: dict) -> bool:
        """A difference whose cause the comparison knows for this source."""
        try:
            case = importlib.import_module(f"cases.{self.source}")
        except ImportError:
            return False
        was, now = before["records"].get(d.record), after["records"].get(d.record)
        return any(hasattr(case, f) and getattr(case, f)(d, was, now) for f in ("cause", "at_switch"))

    def _changed_meanwhile(self, before: dict, after: dict, since: int) -> set[str]:
        """The records of a source that changes all day (`busy` in the settings) on which something happened since `since`: new ones, and
        those whose own last activity moved on. What differs on them came from the source, not from the switch."""
        if not self.s.get("busy"):
            return set()
        out = set()
        for n, r in after["records"].items():
            at, was = r.get("last_activity_at") or 0, before["records"].get(n)
            if at >= since - 60 if was is None else at > (was.get("last_activity_at") or 0):
                out.add(n)
        return out

    # --- the two ways ---

    def switch(self) -> bool:
        if not self._compared():
            raise Stop("the comparison has not had all its days, or one of them was not good. Nothing was changed")
        if self.flag.exists():
            raise Stop("the connector is in charge already. Nothing was changed")
        gate = self.at_gateway()
        if gate["waiting"] or gate["aside"] or gate["held"]:
            raise Stop(f"the gateway still has something of this source ({_left(gate)}). Run `back` first. Nothing was changed")
        if n := self.in_old_queue():
            raise Stop(f"{n} messages of yours still wait in the old queue. Wait until they are delivered, then try again. Nothing was changed")
        if wrong := self.world.warm():
            raise Stop(f"the connector could not read its source: {wrong}. Nothing was changed")
        since = int(time.time())
        if wrong := self._run("the old script", via=False):
            raise Stop(f"{wrong}. Nothing was changed")
        before = self.shown()
        problems, empty, moved, rest, lines = [], [], set(), [], 0
        try:
            # The gateway forgets what it had before, so that it asks for every record: the old script may have written since.
            self.world.gateway(f"update records set fingerprint = null where source = '{self.source}'")
            self.world.gateway(f"update sources set switched_on = 1 where source = '{self.source}'")
            self.flag.write_text(time.strftime("%Y-%m-%d %H:%M\n"))
            wrong = self._run("the connector", via=True)
            after = self.shown()
            problems += [wrong] if wrong else []
            gate = self.at_gateway()
            if gate["aside"] or gate["held"]:
                problems.append(f"the gateway could not pass on everything ({_left(gate)})")
            moved = self._changed_meanwhile(before, after, since)
            lines = sum((r.get("lines") or 0) - (before["records"].get(n, {}).get("lines") or 0) for n, r in after["records"].items() if n not in moved)
            names = {f"{self.source} {n}" for n in moved}
            problems += [d.words() for d in shown.diff(before, after) if d.record not in moved and not self._known(d, before, after)
                         and not (d.field == "on_its_task" and _apart(d.old, d.new) <= names)]
            empty = [n for n, via in after["via"].items() if via is None and shown.empty(after["records"][n])]
            left = [n for n, via in after["via"].items() if via is None and n not in empty]
            # Closed long ago, or dropped by the source: neither of the two sends it any more, and it stays as it is. An open one counts
            # only after days of comparison, which mark every record that either side sends.
            rest = [n for n in left if after["records"][n].get("status") in ("done", "canceled") or "state" in self.s and "status" in after["records"][n]]
            problems += [f"{n}: not taken over by the connector" for n in left if n not in rest]
        except (Exception, KeyboardInterrupt) as e:  # noqa: BLE001 - whatever it was, the source is not left between the two
            problems.append(f"it could not be checked: {str(e) or type(e).__name__}")
        if problems:
            self.say("NOT SWITCHED: " + "; ".join(problems[:5]) + (f"; and {len(problems) - 5} more" if len(problems) > 5 else "") + ". Returning to the old script.")
            self._back(before)
            return False
        self.say(f"SWITCHED. The connector is in charge. {len(after['records'])} records, "
                 + (f"{len(moved)} changed at the source meanwhile, the others the same as before." if moved else "all the same as before.")
                 + (f" {lines} older comments came in that the old script had left out." if lines > 0 else "")
                 + (f" {len(rest)} older ones are sent by neither any more and stay as they are." if rest else "")
                 + (f" {len(empty)} projects have no page in the wiki; their Context panel stays empty." if empty else ""))
        if n := self.in_old_queue():
            self.say(f"LOOK. {n} messages came into the old queue during the switch. What brings them there still has to take them.")
        return True

    def _compared(self) -> bool:
        if "state" not in self.s:
            return True
        days = Path(self.s["state"]).expanduser() / "days.txt"
        said = days.read_text().splitlines() if days.exists() else []
        return len(said) >= self.s.get("days", 3) and all(x.startswith("ok") for x in said)

    def back(self) -> bool:
        if n := self.at_gateway()["commands"]:
            # Closed now, the connector could not tell what became of them, and the old script knows nothing of them.
            raise Stop(f"{n} answers or notes of yours are still on their way to this source. Wait until they have arrived, then try again. Nothing was changed")
        if not self.flag.exists():
            self.say("The old script is in charge already. What the gateway still has is cleared all the same.")
        if n := self.at_gateway()["never_known"]:
            self.say(f"{n} messages of yours are older than a day and nobody can say whether they arrived. Look at their tasks: nothing tells more about them now.")
        if n := self.at_gateway()["unanswered"]:
            self.say(f"{n} messages arrived and have no reply yet. A reply now shows only as a comment on the work, not under your message.")
        return self._back(self.shown())

    def _back(self, before: dict) -> bool:
        self.world.gateway(f"update sources set switched_on = 0 where source = '{self.source}'")
        for _ in range(DRAIN // EVERY):
            if not self.at_gateway()["waiting"]:
                break
            self.world.sleep(EVERY)
        gate = self.at_gateway()
        if gate["waiting"] or gate["aside"] or gate["held"]:
            # The old script sends everything, so nothing of this is needed, and later it would be older than the board.
            self.world.gateway(f"update messages set state = 'dismissed', aside_at = unixepoch() * 1000 where source = '{self.source}' and state in ('waiting', 'aside')")
            self.world.gateway(f"delete from holds where source = '{self.source}'")
            self.say(f"The gateway still had messages that did not reach the board ({_left(gate)}). They were dropped, because the old script sends everything again.")
            if gate["waiting"]:
                self.world.sleep(IN_FLIGHT)
        self.flag.unlink(missing_ok=True)
        if wrong := self._run("the old script", via=False):
            self.say(f"LOOK. The old script is in charge again, but its first run went wrong: {wrong}. It runs again at its usual time; check the Sources page after that.")
            return False
        after = self.shown()
        other = [d.words() for d in shown.diff(before, after)]
        still = [n for n, via in after["via"].items() if via is not None]
        closed = [n for n in still if after["records"][n].get("status") in ("done", "canceled")]
        still = [n for n in still if n not in closed]
        self.say(f"BACK. The old script is in charge. {len(after['records'])} records, "
                 + ("all the same as before." if not other else f"{len(other)} changed: {'; '.join(other[:5])}. That is right if the source changed since the last run. If it did not, look at the board.")
                 + (f" LOOK: the old script does not send {', '.join(still[:5])}, so nothing keeps them up to date." if still else "")
                 + (f" {len(closed)} closed records are too old for the old script to send; they keep the connector's form until it does." if closed else ""))
        return not still

    def status(self) -> None:
        run, gate = self.shown()["run"], self.at_gateway()
        self.say(f"In charge: {'the connector' if self.flag.exists() else 'the old script'}. "
                 f"Last run on the board: {run.get('outcome', 'none')}, {'through the gateway' if run.get('via_gateway') else 'from the old script'}. "
                 f"Gateway: {'open' if gate['switched_on'] else 'closed'} for this source, {_left(gate)}.")


def _apart(a, b) -> set[str]:
    """What is in only one of two lists of names."""
    return set(json.loads(a or "[]")) ^ set(json.loads(b or "[]"))


def _left(gate: dict) -> str:
    return f"{gate['waiting']} waiting, {gate['aside']} set aside, {gate['held']} not closed yet"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("switch", "back", "status"))
    ap.add_argument("--settings", type=Path, required=True)
    a = ap.parse_args(argv)
    s = tomllib.loads(a.settings.expanduser().read_text(encoding="utf-8"))
    shown.sql(s["source"])  # refuses what is no source name
    try:
        if a.what == "status":
            Move(s, World(s)).status()
            return 0
        with Move(s, World(s)) as m:
            return not getattr(m, a.what)()
    except Stop as e:
        print(f"STOPPED: {e}." + ("" if "Nothing was changed" in str(e) or a.what == "status" else " Now run `back`. Until it ends well, the source may not be up to date."), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
