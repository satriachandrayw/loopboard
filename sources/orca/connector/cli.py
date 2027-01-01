"""The Orca command line: the reads the connector makes, and the one command that brings a message of the owner to an item's chat.

Nothing else can be started from here. Every command is matched in full before a process is made, and the child gets PATH, HOME
and LANG only, never a key."""
import json
import os
import re
import subprocess

from talk import SourceFailed

READ_SECONDS = 120
_ARG = r"[A-Za-z0-9][A-Za-z0-9 ._=+/-]{0,199}"
# A page cursor as Orca returns it: base64-like text, or `<ms>:<n>`.
_CURSOR = r"[A-Za-z0-9][A-Za-z0-9._=+/:-]{0,199}"
READS = tuple(re.compile(p) for p in (
    rf"bot\x00item\x00list\x00--bot\x00{_ARG}\x00--all\x00--json\x00--limit\x00100(\x00--cursor\x00{_CURSOR})?",
    r"bot\x00item\x00show\x00[0-9]{1,9}(\x00--after\x00e[0-9]{1,15})?\x00--json",
    r"bot\x00list\x00--json",
    r"repo\x00list\x00--json",
    r"orchestration\x00worker-show\x00--dispatch\x00[A-Za-z0-9_-]{1,64}\x00--json",
    r"automations\x00list\x00--json",
    r"orchestration\x00request-show\x00--request\x00[0-9a-f-]{36}\x00--json"))
# How a message goes to the chat that owns an item. Orca takes no message without a sender, and this runs in no chat, so the item's own
# bot is named. Orca keeps the request by its id: the same one again is not carried out again, and `request-show` says whether it was.
SAY = ("orchestration", "send", "--from", "bot:{bot}", "--to", "bot:{bot}", "--item", "{number}", "--type", "handoff", "--subject", "{subject}", "--body-file", "{file}",
       "--retry-request", "{request}", "--json")
# Orca's words for "nobody knows whether it was carried out". Any other code is a no.
NOBODY_KNOWS = {"runtime_unavailable", "remote_runtime_unavailable", "runtime_timeout", "invalid_runtime_response", "delivery_in_progress", "request_mismatch",
                "operation_unknown"}


class Failed(Exception):
    """One command gave no usable answer. `code`: Orca's own word for why, when it gave one."""

    def __init__(self, why: str, code: str | None = None):
        super().__init__(why)
        self.code = code


class Gone(Failed):
    """Orca no longer has what was asked for."""


class NotConfirmed(Failed):
    """The message may have gone or not."""


def _code(said) -> str | None:
    error = said.get("error") if isinstance(said, dict) else None
    code = error.get("code") if isinstance(error, dict) else error
    return code if isinstance(code, str) else None


def _child_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}


def _fill(arg: str, what: dict[str, str]) -> str:
    for k, v in what.items():
        arg = arg.replace("{" + k + "}", v)
    return arg


def _not_sent(said) -> bool:
    """Whether Orca says itself that the request never left this command."""
    try:
        return said["error"]["data"]["requestSent"] is False
    except (KeyError, TypeError):
        return False


class Orca:
    def __init__(self, program: str):
        self.program = program

    def _run(self, args: list[str], seconds: float):
        return subprocess.run([self.program, *args], capture_output=True, text=True, timeout=seconds, env=_child_env(), stdin=subprocess.DEVNULL)

    def read(self, *args: str):
        """The `result` of one read."""
        if not any(p.fullmatch("\x00".join(args)) for p in READS):
            raise Failed("a command this connector may not run")
        try:
            r = self._run(list(args), READ_SECONDS)
        except subprocess.TimeoutExpired:
            raise Failed(f"Orca did not answer in {READ_SECONDS} seconds") from None
        except (OSError, ValueError) as e:
            raise SourceFailed(f"Orca cannot be started: {type(e).__name__}") from None
        try:
            said = json.loads(r.stdout)
        except ValueError:
            said = None
        code = _code(said)
        if code and code.endswith("not_found"):
            raise Gone(f"Orca says: {code}", code)
        if r.returncode != 0 or not isinstance(said, dict) or not said.get("ok"):
            raise Failed(f"Orca says: {code}" if code else f"Orca stopped with exit code {r.returncode}" if r.returncode else "Orca gave no usable answer", code)
        return said.get("result")

    def say(self, seconds: float, **what: str) -> None:
        """Bring the text in `file` to the chat that owns the item `number` of `bot`. Returns when Orca confirmed it."""
        args = [_fill(a, what) for a in SAY]
        try:
            r = self._run(args, seconds)
        except subprocess.TimeoutExpired:
            raise NotConfirmed("Orca did not confirm it in time") from None
        except OSError as e:
            raise Failed(f"Orca cannot be started: {type(e).__name__}") from None
        try:
            said = json.loads(r.stdout)
        except ValueError:
            said = None
        if r.returncode == 0 and isinstance(said, dict) and said.get("ok"):
            return
        if (code := _code(said)) and (code not in NOBODY_KNOWS or _not_sent(said)):
            raise Failed(f"Orca says: {code}", code)
        raise NotConfirmed(f"Orca says: {code}" if code else f"Orca stopped with exit code {r.returncode}")

    def standing(self, request: str) -> str:
        """`completed`: this request was carried out. `pending`: it may be. `absent`: Orca does not know it."""
        try:
            got = self.read("orchestration", "request-show", "--request", request, "--json")
        except Gone:
            return "absent"
        said = got.get("state") if isinstance(got, dict) else None
        if said not in ("completed", "pending", "absent"):
            raise Failed("what Orca says of a request has another form")
        return said
