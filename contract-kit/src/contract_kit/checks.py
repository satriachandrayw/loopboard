"""What a check is, and how the kit runs and reports them."""
from __future__ import annotations

from dataclasses import dataclass


class Failed(Exception):
    """The thing under test broke a rule."""


class NotChecked(Exception):
    """The check does not apply to the thing under test."""


@dataclass
class Result:
    name: str
    rule: str
    outcome: str  # pass, fail or skip
    why: str = ""


def expect(ok, why: str) -> None:
    if not ok:
        raise Failed(why)


def run(checks, make, only=()) -> list[Result]:
    """Run each check with a fresh `make()`. The first line of a check's docstring is the rule it stands for."""
    out = []
    for c in checks:
        name = c.__name__.replace("_", "-")
        if only and name not in only:
            continue
        rule = " ".join((c.__doc__ or "").split())
        try:
            c(make())
            out.append(Result(name, rule, "pass"))
        except NotChecked as e:
            out.append(Result(name, rule, "skip", str(e)))
        except Failed as e:
            out.append(Result(name, rule, "fail", str(e)))
        except Exception as e:  # noqa: BLE001 - an answer nobody planned for is a fault of the thing under test
            out.append(Result(name, rule, "fail", f"unexpected: {type(e).__name__}: {e}"))
    return out
