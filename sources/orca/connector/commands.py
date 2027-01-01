"""Carries out the owner's commands: each becomes one message in the chat that owns the item, and its bot goes on from there.

A message is one request to Orca, with an id worked out from the command's. Orca keeps the request: it says whether it was carried out
(`request-show`), and the same id again is not carried out a second time. So before anything is sent Orca is asked, and after a send that
was not confirmed it is asked again. A run that stopped halfway, a second run or an answer that got lost never brings a message twice.
What nobody can tell is reported `unsure`, and a later run asks before it does anything.

Every message also ends with the mark `[loopboard <command id>]`, which the bot repeats in its reply. Orca shows the message in the chat
only, never on the item.

An item that is done takes a message: its bot opens it again. One that is canceled does not."""
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

import history
from cli import Failed, Gone, NotConfirmed
from history import MARK, by_bot, part, said
from talk import GatewayFailed, one_line

TAKE, ROUNDS = 5, 4  # commands at a time, and how often in one run
SPARE = 60  # seconds of the hold that must be left when a message starts
SAY_SECONDS = 60
EVIDENCE_MAX, REPLY_MAX, TEXT_MAX = 300, 4000, 6000
QUIET = 1800  # seconds the bot has to write a reply with the mark, before something else it did on the item counts

HEAD = {"note": "writes", "answer": "answers your question", "send_back": "sends this back. What to change", "revise": "asks for a change", "cancel": "asks you to stop this work",
        "merge": "asks you to merge this pull request", "close": "asks you to close this pull request without merging it", "validate": "asks you to check this work"}
TAIL = {"note": "Act on it or answer it.", "answer": "Go on with it.", "send_back": "Open the item again if it is closed.", "revise": "Open the item again if it is closed.",
        "cancel": "Stop its workers, then close the item as canceled.", "merge": "Check first that it can be merged.", "close": "",
        "validate": "Only check: change nothing and start no other work. Say for each point met, not met or can't tell, with what you saw."}


def request_of(cid: str) -> str:
    """Orca's id for the request that carries out this command: the same one in every run."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"loopboard:{cid}"))


def subject(c: dict) -> str:
    key = (c.get("task") or {}).get("key")
    return f"Your owner {HEAD[c['kind']].split('.')[0]}" + (f": {key}" if key else "")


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
    out.append(f"{TAIL[kind]} Then reply with a comment on this item that ends with [loopboard {c['id']}], so that the owner sees it under his message.".strip())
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
                except Exception as e:  # noqa: BLE001 - one must not hold up the others. The gateway gives it out again, and then Orca is asked first
                    print(f"command {c.get('id')}: {type(e).__name__}: {e}", file=sys.stderr)
            if len(line) < TAKE:
                return

    # --- one command ---

    def _look(self, number: int, c: dict) -> tuple[str, str | None]:
        """(`there`, `maybe` or `no`, the last event on the item before the message: its reply comes after that)."""
        state = self.found.states.get(str(number)) or {}
        stands = self.orca.standing(request_of(c["id"]))
        try:
            rows, _ = history.events(self.orca, number, state.get("last_event"))
        except Gone:  # the item is; what was sent for it was sent
            return {"absent": "no", "pending": "maybe"}.get(stands, "there"), None
        if stands == "absent":
            return "no", rows[-1]["id"] if rows else state.get("last_event")
        if stands == "pending":
            return "maybe", None
        given = datetime.fromisoformat(c["at"]).timestamp() * 1000 if c.get("at") else 0
        everything, _ = history.events(self.orca, number, None)  # when it was sent is not known here any more: no reply is older than the command
        return "there", next((e["id"] for e in reversed(everything) if e.get("id") and (e.get("at") or 0) <= given), None)

    def carry_out(self, c: dict, began: float) -> None:
        kind = c.get("kind")
        if kind not in HEAD:
            return self.report(c, "not_sent", "Orca does not know this kind of message", reason="unknown_command")
        number = str(c.get("record") or "").partition("/")[0]
        if not number.isdigit():
            return self.report(c, "not_sent", "no Orca item has this id", reason="record_not_found")
        # 1. Ask, whatever else is known: a run that stopped may have sent it.
        try:
            there, before = self._look(int(number), c)
        except Failed as e:
            return self._cannot_look(c, str(e))
        if there == "there":
            return self._arrived(c, number, before)
        if there == "maybe" and not c.get("unsure"):
            return self.report(c, "unsure", "Orca has it, and cannot say yet whether it arrived")
        # It still says so after the hold: Orca stopped on the way. The same request again is how it finds out, and never a second message.
        # 2. May it still go?
        item = self.found.items.get(number)
        if there != "maybe" and datetime.fromisoformat(c["expires_at"]).timestamp() <= self.clock():
            return self.report(c, "not_sent", "it waited more than 24 hours", reason="too_old")
        if item is None:
            if there == "maybe":
                return self.report(c, "unsure", "Orca had it, and its item cannot be found any more")
            if self.found.complete and number not in self.found.quiet:
                return self.report(c, "not_sent", f"Orca has no item {number}", reason="record_not_found")
            return self._cannot_look(c, "the bot that has the item could not be read")
        if item.get("status") == "canceled" and there != "maybe":
            return self.report(c, "not_sent", f"item {number} is canceled", reason="record_canceled")
        if kind in ("merge", "close") and not c.get("about"):
            return self.report(c, "not_sent", "it does not say which pull request", reason="refused")
        left = c["lease_seconds"] - (self.mono() - began)
        if left < SPARE + 10:
            return None  # a later run gets it
        # 3. Act. Orca's yes is the proof; without it, ask once more.
        b = self.found.bots[number]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                text = Path(tmp) / "message.md"
                text.write_text(words(c), encoding="utf-8")
                self.orca.say(min(SAY_SECONDS, left - SPARE), bot=b.id, number=number, file=str(text), subject=subject(c), request=request_of(c["id"]))
            return self._arrived(c, number, before)
        except Failed as e:
            why = e
        try:
            there, _ = self._look(int(number), c)
        except Failed as e:
            return self.report(c, "unsure", f"sent, but Orca could not be asked after it: {e}")
        if there == "there":
            return self._arrived(c, number, before)
        if there == "maybe" or isinstance(why, NotConfirmed):  # Orca says itself that not knowing a request proves nothing
            return self.report(c, "unsure", str(why))
        return self.report(c, "waiting", str(why), reason="source_down")

    def _arrived(self, c: dict, number: str, before: str | None) -> None:
        self.report(c, "delivered", f"in the chat of item {number}", ref=before or "e0")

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
            replies = [e for e in rows if said(e) and by_bot(e) and e["id"] not in used]
            names = lambda e: set(MARK.findall(said(e))) | {i for i in mine if i in said(e)}  # noqa: E731
            reply = next((e for e in replies if c["id"] in names(e)), None)
            # A comment without the mark may be about the work it was doing anyway, so the one with it gets half an hour.
            plain = None if reply else next((e for e in replies if not names(e)), None)
            if plain and self.clock() >= plain["at"] / 1000 + QUIET:
                reply = plain
            if reply:
                used.add(reply["id"])
                self.report(c, "acted", f"its bot wrote on item {number}", reply=MARK.sub("", said(reply)).strip()[:REPLY_MAX] or "Done.", reply_by=self._bot(number), ref=c["ref"])
                continue
            # Moving the item is an act too, but no answer to a check. For a note the reply is worth some more patience.
            moved = next((e for e in rows if e.get("kind") == "status" and by_bot(e)), None) if c["kind"] != "validate" else None
            due = min((x for x in (plain and plain["at"] / 1000 + QUIET, moved and moved["at"] / 1000 + (QUIET if c["kind"] == "note" else 0)) if x), default=None)
            if moved and not plain and self.clock() >= due:
                self.report(c, "acted", f"item {number} is now {part(moved, 'data').get('to') or 'moved'}", ref=c["ref"])
                continue
            now_seen[c["id"]] = [activity, due]
        return now_seen

    def _bot(self, number: str) -> str:
        b = self.found.bots.get(number)
        return (b.name if b else "the agent")[:100]

