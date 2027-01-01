"""Carries out the owner's commands: each becomes one comment of his on the item that has the work, once, and its bot goes on from there.

Every message ends with the mark `[loopboard <command id>]`. That is how a command is recognised: before anything is sent, the item's
own history is read again and searched for it. So a run that stopped halfway, a second run, or an answer that got lost never puts a
message there twice. One that was sent but not confirmed is reported `unsure`, and a later run looks before it does anything.

An item that is done takes a message: its bot opens it again. One that is canceled does not."""
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import history
from cli import Failed, Gone, NotConfirmed
from history import MARK, by_bot, part, said
from talk import GatewayFailed, Refused, one_line

TAKE, ROUNDS = 5, 4  # commands at a time, and how often in one run
SPARE = 60  # seconds of the hold that must be left when a message starts
SAY_SECONDS = 60
EVIDENCE_MAX, REPLY_MAX, TEXT_MAX = 300, 4000, 6000
QUIET = 1800  # seconds an agent that only moved the item has to write its reply

HEAD = {"note": "writes", "answer": "answers your question", "send_back": "sends this back. What to change", "revise": "asks for a change", "cancel": "asks you to stop this work",
        "merge": "asks you to merge this pull request", "close": "asks you to close this pull request without merging it", "validate": "asks you to check this work"}
TAIL = {"note": "Act on it or answer it.", "answer": "Go on with it.", "send_back": "Open the item again if it is closed.", "revise": "Open the item again if it is closed.",
        "cancel": "Stop its workers, then close the item as canceled.", "merge": "Check first that it can be merged.", "close": "",
        "validate": "Only check: change nothing and start no other work. Say for each point met, not met or can't tell, with what you saw."}


def words(c: dict) -> str:
    """The message as it stands on the item."""
    task, kind = c.get("task") or {}, c["kind"]
    about = f" about {task['key']} “{task.get('summary', '')}”" if task.get("key") else ""
    out = [f"The owner{about} {HEAD[kind]}:" if kind not in ("cancel", "validate") or c.get("text") else f"The owner{about} {HEAD[kind]}."]
    if c.get("about"):
        out.append(c["about"])
    if c.get("text"):
        out.append(c["text"])
    if kind == "validate":
        points = task.get("done_when") or []
        out.append("\n".join(f"{n}. {p}" for n, p in enumerate(points, 1)) or "Check what the item itself asks for.")
    if task.get("url"):
        out.append(f"The task: {task['url']}")
    out.append(f"{TAIL[kind]} Then reply with a comment on this item.".strip())
    return "\n\n".join(out)[:TEXT_MAX] + f"\n\n[loopboard {c['id']}]"


class Desk:
    def __init__(self, orca, gateway, found, *, human: str, clock=time.time, mono=time.monotonic):
        self.orca, self.gateway, self.found, self.human, self.clock, self.mono = orca, gateway, found, human, clock, mono

    def report(self, c: dict, status: str, evidence: str, **more) -> None:
        body = {"contract": 1, "status": status, "evidence": one_line(evidence, EVIDENCE_MAX), **({"lease": c["lease"]} if "lease" in c else {}), **more}
        try:
            self.gateway.ask("POST", f"/commands/{c['id']}/report", body)
        except GatewayFailed as e:  # the gateway gives the command out again, and the next run finds what this one did
            print(f"command {c['id']}: the report did not arrive: {e}", file=sys.stderr)

    def carry_out_all(self) -> None:
        for _ in range(ROUNDS):
            began = self.mono()
            try:
                line = self.gateway.ask("POST", "/commands/take", {"contract": 1, "limit": TAKE}).get("commands") or []
            except GatewayFailed as e:
                print(f"no commands taken: {e}", file=sys.stderr)
                return
            for c in line:
                try:
                    self.carry_out(c, began)
                except Refused as e:
                    print(f"command {c.get('id')}: {e}", file=sys.stderr)
            if len(line) < TAKE:
                return

    # --- one command ---

    def _find(self, number: int, cid: str) -> str | None:
        """The event of the comment that carries out this command, from the item's own history."""
        state = self.found.states.get(str(number)) or {}
        if cid in state.get("marks", {}):
            return state["marks"][cid]
        rows, whole = history.events(self.orca, number, state.get("last_event"))
        if hit := next((e["id"] for e in rows if history.mark_of(e) == cid), None):
            return hit
        if not whole:
            raise Failed("the history of the item is too long to read at once")
        return None

    def carry_out(self, c: dict, began: float) -> None:
        kind, record = c.get("kind"), str(c.get("record") or "")
        if kind not in HEAD:
            return self.report(c, "not_sent", "Orca does not know this kind of message", reason="unknown_command")
        number = record.partition("/")[0]
        if not number.isdigit():
            return self.report(c, "not_sent", "no Orca item has this id", reason="record_not_found")
        # 1. Look, whatever else is known: it may be there from a run that stopped.
        try:
            there = self._find(int(number), c["id"])
        except Gone:
            there = None
        except Failed as e:
            return self._cannot_look(c, str(e))
        if there:
            return self.report(c, "delivered", f"on item {number}", ref=there)
        # 2. May it still go?
        item = self.found.items.get(number)
        if datetime.fromisoformat(c["expires_at"]).timestamp() <= self.clock():
            return self.report(c, "not_sent", "it waited more than 24 hours", reason="too_old")
        if item is None:
            if self.found.complete:
                return self.report(c, "not_sent", f"Orca has no item {number}", reason="record_not_found")
            return self._cannot_look(c, "the bot that has the item could not be read")
        if item.get("status") == "canceled":
            return self.report(c, "not_sent", f"item {number} is canceled", reason="record_canceled")
        if kind in ("merge", "close") and not c.get("about"):
            return self.report(c, "not_sent", "it does not say which pull request", reason="refused")
        left = c["lease_seconds"] - (self.mono() - began)
        if left < SPARE + 10:
            return None  # a later run gets it
        # 3. Act, then look again: only the item itself says that it arrived.
        try:
            with tempfile.TemporaryDirectory() as tmp:
                text = Path(tmp) / "message.md"
                text.write_text(words(c), encoding="utf-8")
                self.orca.say(int(number), str(text), min(SAY_SECONDS, left - SPARE))
            why = None
        except Failed as e:
            why = e
        try:
            there = self._find(int(number), c["id"])
        except Failed as e:
            return self.report(c, "unsure", f"sent, but the item could not be read after it: {e}")
        if there:
            return self.report(c, "delivered", f"on item {number}", ref=there)
        if why is None or isinstance(why, NotConfirmed):
            return self.report(c, "unsure", str(why or "Orca took it, but it is not on the item yet"))
        return self.report(c, "waiting", str(why), reason="source_down")

    def _cannot_look(self, c: dict, why: str) -> None:
        if c.get("unsure"):  # it may be there already
            return self.report(c, "unsure", f"could not look: {why}")
        return self.report(c, "waiting", why, reason="source_down")

    # --- replies ---

    def collect_replies(self, seen: dict) -> dict:
        """Reports the agent's reply to each message that arrived. `seen`: command -> the item's activity when it was last looked at."""
        try:
            line = self.gateway.ask("GET", "/commands/delivered").get("commands") or []
        except GatewayFailed as e:
            print(f"no replies collected: {e}", file=sys.stderr)
            return seen
        now_seen, used, mine = {}, set(), {c["id"] for c in line}
        for c in sorted(line, key=lambda c: (c["delivered_at"], c["id"])):
            number = str(c.get("record") or "").partition("/")[0]
            item = self.found.items.get(number)
            activity = (item or {}).get("lastActivityAt")
            if not number.isdigit() or not c.get("ref") or item is None:
                continue
            waits = seen.get(c["id"])
            if waits and waits[0] == activity and (waits[1] is None or self.clock() < waits[1]):
                now_seen[c["id"]] = waits
                continue
            try:
                rows, _ = history.events(self.orca, int(number), c["ref"])
            except Failed as e:
                print(f"command {c['id']}: its reply could not be looked for: {e}", file=sys.stderr)
                continue
            replies = [e for e in rows if said(e) and by_bot(e) and history.mark_of(e) is None and e["id"] not in used]
            names = lambda e: set(MARK.findall(said(e))) | {i for i in mine if i in said(e)}  # noqa: E731
            reply = next((e for e in replies if c["id"] in names(e)), None) or next((e for e in replies if not names(e)), None)
            if reply:
                used.add(reply["id"])
                self.report(c, "acted", f"its bot wrote on item {number}", reply=said(reply).strip()[:REPLY_MAX], reply_by=self._bot(number), ref=c["ref"])
                continue
            # Moving the item is an act too; only for a note and a check is the reply worth some more patience.
            moved = next((e for e in rows if e.get("kind") == "status" and by_bot(e)), None)
            due = moved and moved["at"] / 1000 + (QUIET if c["kind"] in ("note", "validate") else 0)
            if moved and self.clock() >= due:
                self.report(c, "acted", f"item {number} is now {part(moved, 'data').get('to') or 'moved'}", ref=c["ref"])
                continue
            now_seen[c["id"]] = [activity, due]
        return now_seen

    def _bot(self, number: str) -> str:
        b = self.found.bots.get(number)
        return (b.name if b else "the agent")[:100]

