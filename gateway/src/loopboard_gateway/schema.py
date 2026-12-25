"""What is wrong with a message, by docs/contract.schema.json. No library: only the words of JSON Schema that file uses, so
the Worker starts fast and has nothing to update. A test holds it to the same verdicts as the jsonschema package."""
import json
import re
from datetime import datetime
from functools import cache

from .contract import SCHEMA

DEFS = SCHEMA["$defs"]
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


@cache
def _pattern(p: str):
    # `$` also matches before a last line break; the contract means the end.
    return re.compile(p[:-1] + r"\Z" if p.endswith("$") else p)


def _is(kind: str, v) -> bool:
    if kind == "integer":
        return not isinstance(v, bool) and (isinstance(v, int) or isinstance(v, float) and v.is_integer())
    return isinstance(v, _TYPES[kind])


def _on_the_calendar(text: str) -> bool:
    """The pattern lets 31 February through."""
    try:
        datetime.fromisoformat(text).timestamp()
        return True
    except (ValueError, OverflowError):
        return False


def _same(a, b) -> bool:
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _say(at: str, v, what: str) -> str:
    shown = json.dumps(v, ensure_ascii=False)
    return f"{at or 'it'}: {shown if len(shown) < 60 else shown[:60] + '…'} {what}"[:300]


def _walk(node: dict, v, at: str):
    """Each fault as one sentence. The first one is what the connector's author reads."""
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[1]
        yield from _walk(DEFS[name], v, at)
        if name == "time" and isinstance(v, str) and fits(DEFS[name], v) and not _on_the_calendar(v):
            yield _say(at, v, "is no real time")
    if "type" in node and not _is(node["type"], v):
        yield _say(at, v, f"must be of type {node['type']!r}")
        return
    if "const" in node and not _same(v, node["const"]):
        yield _say(at, v, f"must be {node['const']}")
    if "enum" in node and not any(_same(v, x) for x in node["enum"]):
        yield _say(at, v, f"must be one of {', '.join(map(str, node['enum']))}")
    if isinstance(v, str):
        if len(v) < node.get("minLength", 0):
            yield _say(at, v, "is too short")
        if len(v) > node.get("maxLength", len(v)):
            yield _say(at, v, f"is longer than {node['maxLength']} characters")
        if "pattern" in node and not _pattern(node["pattern"]).search(v):
            yield _say(at, v, f"must match {node['pattern']}")
    if _is("integer", v):
        if v < node.get("minimum", v) or v > node.get("maximum", v):
            yield _say(at, v, "is outside the range")
    if isinstance(v, list):
        if len(v) < node.get("minItems", 0):
            yield f"{at or 'it'}: must hold at least {node['minItems']}"
        if len(v) > node.get("maxItems", len(v)):
            yield f"{at or 'it'}: holds {len(v)}, more than {node['maxItems']}"
        if "items" in node:
            for n, x in enumerate(v):
                yield from _walk(node["items"], x, f"{at}[{n}]")
    if isinstance(v, dict):
        for k in node.get("required", ()):
            if k not in v:
                yield f"{at}.{k} is missing" if at else f"{k} is missing"
        for k, sub in node.get("properties", {}).items():
            if k in v:
                yield from _walk(sub, v[k], f"{at}.{k}" if at else k)
    for sub in node.get("allOf", ()):
        yield from _walk(sub, v, at)
    if "anyOf" in node and not any(fits(sub, v) for sub in node["anyOf"]):
        yield _say(at, v, "fits none of the allowed forms")
    if "not" in node and fits(node["not"], v):
        yield _say(at, v, "is not allowed here")
    if "if" in node:
        yield from _walk(node.get("then" if fits(node["if"], v) else "else", {}), v, at)


def fits(node: dict, v) -> bool:
    return next(_walk(node, v, ""), None) is None


def problem(part: str, v) -> str | None:
    """The first thing that is wrong with `v` as this part of the contract, or None."""
    return next(_walk(DEFS[part], v, ""), None)


def _properties(node: dict, v) -> dict:
    out = dict(node.get("properties", {}))
    if "$ref" in node:
        out |= _properties(DEFS[node["$ref"].rsplit("/", 1)[1]], v)
    for n in node.get("allOf", ()):
        if "if" not in n:
            out |= _properties(n, v)
        elif "properties" in n.get("then", {}) and fits(n["if"], v):
            out |= _properties(n["then"], v)
    return out


def _items(node: dict) -> dict | None:
    return _items(DEFS[node["$ref"].rsplit("/", 1)[1]]) if "$ref" in node else node.get("items")


def unknown(part: str, value) -> list[str]:
    """The fields the contract does not know, as paths."""
    def walk(node, v, at):
        if isinstance(v, dict) and (known := _properties(node, v)):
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
