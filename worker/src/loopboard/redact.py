"""Hide secret and token text in what the Worker shows (a task's activity rows): known token shapes, a value
after a secret's name (`password=`, `"token": "..."`), a bearer credential and a PEM private key all become
`[redacted]`. Ordinary text, commit SHAs and URLs stay as they are."""
import re

REDACTED = "[redacted]"

_SHAPES = [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    r"\blb_[A-Za-z0-9_-]{20,}",                                  # Loopboard API tokens
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bsk-[A-Za-z0-9][A-Za-z0-9_-]{19,}",                       # OpenAI, Anthropic and similar keys
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
    r"\bglpat-[A-Za-z0-9_-]{20,}",
    r"\bAIza[A-Za-z0-9_-]{30,}",
    r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",   # JWTs
]
_SHAPE_RE = re.compile("|".join(f"(?:{s})" for s in _SHAPES), re.S)
# `Bearer <credential>` keeps the word, hides the credential.
_BEARER_RE = re.compile(r"(\b(?:Bearer|Basic)\s+)(?!\[redacted\])([A-Za-z0-9._~+/=-]{8,})", re.I)
# A value after a secret's name: `password=x`, `api_key: x`, `"token": "x"`.
_NAMED_RE = re.compile(
    r"""(\b["']?(?:password|passwd|pwd|secret|client_secret|api[_-]?key|access[_-]?key|private[_-]?key|"""
    r"""auth[_-]?token|access[_-]?token|refresh[_-]?token|token)["']?\s*[:=]\s*["']?)(?!\[redacted\])([^\s"',;&]+)""",
    re.I)


def _text(s: str) -> str:
    s = _SHAPE_RE.sub(REDACTED, s)
    s = _BEARER_RE.sub(lambda m: m.group(1) + REDACTED, s)
    return _NAMED_RE.sub(lambda m: m.group(1) + REDACTED, s)


def redact(v):
    """A copy of `v` (str, or lists and dicts of them) with secret text hidden; other values as they are."""
    if isinstance(v, str):
        return _text(v)
    if isinstance(v, dict):
        return {k: redact(x) for k, x in v.items()}
    if isinstance(v, list):
        return [redact(x) for x in v]
    return v
