"""docs/contract.schema.json as questions a check can ask: what is wrong with this part, and which fields are unknown."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator

PATH = Path(__file__).resolve().parents[3] / "docs" / "contract.schema.json"
SCHEMA = json.loads(PATH.read_text(encoding="utf-8"))
DEFS = SCHEMA["$defs"]


@cache
def _validator(part: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"#/$defs/{part}", "$defs": DEFS})


def _path(steps) -> str:
    out = ""
    for s in steps:
        out += f"[{s}]" if isinstance(s, int) else f".{s}" if out else s
    return out


def _say(e) -> str:
    at = _path(e.absolute_path)
    if e.validator == "required":
        name = next(k for k in e.validator_value if k not in e.instance)
        return f"{at}.{name} is missing" if at else f"{name} is missing"
    shown = json.dumps(e.instance, ensure_ascii=False)
    what = f"must match {e.validator_value}" if e.validator == "pattern" else e.message.rsplit(" is ", 1)[-1].replace(
        "not of type", "must be of type") if e.validator in ("type", "enum") else e.message if len(e.message) < 120 else f"breaks {e.validator}"
    return f"{at or 'it'}: {shown if len(shown) < 60 else shown[:60] + '…'} {what}"[:300]


def problems(part: str, value) -> list[str]:
    """What is wrong with `value` as this part of the contract, one sentence each; empty when it is right."""
    return [_say(e) for e in sorted(_validator(part).iter_errors(value), key=lambda e: [str(p) for p in e.absolute_path])]


def _properties(node: dict, value) -> dict:
    """The fields a node of the schema knows for this value."""
    out = dict(node.get("properties", {}))
    if "$ref" in node:
        out |= _properties(DEFS[node["$ref"].rsplit("/", 1)[1]], value)
    for n in node.get("allOf", ()):
        if "if" not in n:
            out |= _properties(n, value)
        elif "properties" in n.get("then", {}) and Draft202012Validator({**n["if"], "$defs": DEFS}).is_valid(value):
            out |= _properties(n["then"], value)
    return out


def _items(node: dict) -> dict | None:
    if "$ref" in node:
        return _items(DEFS[node["$ref"].rsplit("/", 1)[1]])
    return node.get("items")


def unknown(part: str, value) -> list[str]:
    """The fields the contract does not know, as paths."""
    def walk(node, v, at):
        if isinstance(v, dict):
            known = _properties(node, v)
            if not known:
                return
            for k, x in v.items():
                path = f"{at}.{k}" if at else k
                if k not in known:
                    yield path
                else:
                    yield from walk(known[k], x, path)
        elif isinstance(v, list) and (items := _items(node)):
            for n, x in enumerate(v):
                yield from walk(items, x, f"{at}[{n}]")
    return list(walk({"$ref": f"#/$defs/{part}"}, value, ""))
