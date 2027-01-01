import json
import re
import time

from fastapi import FastAPI, Request

from loopboard.auth import AccessConfig, AuthError, Principal, require, web_crypto_verify
from loopboard.db import Repo
from loopboard.plugins import PLUGINS, enabled


API_HEADERS = ((b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store"))


class ApiHeaders:
    """Pure ASGI middleware: every /api/* response gets nosniff and no-store."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {h for h, _ in API_HEADERS}
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                message = {**message, "headers": headers + list(API_HEADERS)}
            await send(message)

        return await self.app(scope, receive, send_with_headers)


def build_app(*, db=None, clock=None, access=None, jwks=None, verify_sig=None, fetch_certs=None,
              answer_enabled=None, evidence_since=None, format_since=None, obsidian=None,
              nudge_enabled=None, bump_agents=None, front_desk=None, telegram_topic_url=None, paperclip_notes=None,
              paperclip_answers=None, gateway=None, reader=None, plugins=None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(ApiHeaders)
    if db is not None:
        app.state.repo = Repo(db)
    app.state.clock = clock or time.time
    app.state.access = access
    app.state.jwks = jwks if jwks is not None else {}
    app.state.verify_sig = verify_sig
    app.state.fetch_certs = fetch_certs
    app.state.answer_enabled = answer_enabled
    app.state.evidence_since = evidence_since
    app.state.format_since = format_since
    app.state.obsidian = obsidian
    app.state.nudge_enabled = nudge_enabled
    app.state.bump_agents = bump_agents
    app.state.front_desk = front_desk
    app.state.telegram_topic_url = telegram_topic_url
    app.state.paperclip_notes = paperclip_notes
    app.state.paperclip_answers = paperclip_answers
    app.state.gateway = gateway
    app.state.reader = reader
    app.state.plugins = plugins

    @app.get("/api/health")
    async def health(request: Request, p: Principal = require("read")):
        # Answering is owner-only: a token is never the owner, so it never sees the answer controls.
        enabled = get_answer_enabled(request) and p.kind == "access"
        vault, prefix = get_obsidian(request)
        out = {"ok": True, "principal": p.name, "answer_enabled": enabled,
               "obsidian_vault": vault, "obsidian_prefix": prefix}
        if get_nudge_enabled(request):
            out["nudge_enabled"] = True  # only while switched on, so the off response is the one before the nudge
        if get_bump_agents(request) is not None:
            out["bump_enabled"] = True  # the same for the bump box (issue #30)
        topic_url = get_telegram_topic_url(request)
        if topic_url:
            out["telegram_topic_url"] = topic_url  # only when set: where a Telegram topic's link starts
        if on := get_plugins(request):
            out["plugins"] = on  # only while some are on, so the off response is the one before plugins
        return out

    from loopboard.routes import ingest as ingest_routes

    from loopboard.routes import writes as writes_routes

    app.include_router(ingest_routes.router)
    app.include_router(writes_routes.router)
    from loopboard.routes import reads as reads_routes

    app.include_router(reads_routes.router)
    from loopboard.routes import mcp as mcp_routes

    app.include_router(mcp_routes.router)
    from loopboard.routes import decisions as decisions_routes

    app.include_router(decisions_routes.router)
    from loopboard.routes import card_answers as card_answers_routes

    app.include_router(card_answers_routes.router)
    from loopboard.routes import questions as questions_routes

    app.include_router(questions_routes.router)
    from loopboard.routes import filing as filing_routes

    app.include_router(filing_routes.router)
    from loopboard.routes import runners as runners_routes

    app.include_router(runners_routes.router)
    from loopboard.routes import gateway as gateway_routes

    app.include_router(gateway_routes.router)
    from loopboard.routes import plugins as plugin_routes

    app.include_router(plugin_routes.router)
    return app


def get_repo(request: Request) -> Repo:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        repo = Repo(request.scope["env"].DB)
    return repo


def get_now(request: Request) -> int:
    return int(request.app.state.clock())


def get_reader(request: Request):
    """(mode, Clef) of the filing reader (docs/design-filing-reader.md): off unless FILING_READER is `suggest` or `auto`. Clef
    is an async callable, or None with no `AI` binding: then no answer is taken."""
    from loopboard.reader import CLEF_ID

    override = getattr(request.app.state, "reader", None)
    if override is not None:
        return override
    env = request.scope.get("env")
    mode = str(getattr(env, "FILING_READER", "") or "").strip().lower()
    return mode or "off", clef(getattr(env, "AI", None), CLEF_ID)


def clef(binding, model: str):
    """An async callable that sends a Clef body to Workers AI and returns the reply as Python data; None with no binding."""
    if binding is None:
        return None

    async def call(body):
        import js
        from pyodide.ffi import to_js

        res = await binding.run(model, to_js(body, dict_converter=js.Object.fromEntries))
        return res.to_py() if hasattr(res, "to_py") else res

    return call


def get_access(request: Request):
    access = getattr(request.app.state, "access", None)
    if access is not None:
        return access
    env = request.scope.get("env")
    team = getattr(env, "ACCESS_TEAM_DOMAIN", "") if env is not None else ""
    aud = getattr(env, "ACCESS_AUD", "") if env is not None else ""
    return AccessConfig(team, aud) if team and aud else None


def get_answer_enabled(request: Request) -> bool:
    """The decision answer route is off unless DECISIONS_ANSWER_ENABLED is exactly 'true'."""
    override = getattr(request.app.state, "answer_enabled", None)
    if override is not None:
        return bool(override)
    env = request.scope.get("env")
    return getattr(env, "DECISIONS_ANSWER_ENABLED", "") == "true"


def get_nudge_enabled(request) -> bool:
    """The nudge (a runner-queue `comment` from the task page) is off unless NUDGE_ENABLED is exactly 'true': the
    runner must know the kind first, or it would read a comment as a send-back (docs/design-task-page-f.md)."""
    override = getattr(request.app.state, "nudge_enabled", None)
    if override is not None:
        return bool(override)
    env = request.scope.get("env")
    return getattr(env, "NUDGE_ENABLED", "") == "true"


def parse_bump_agents(value) -> dict[str, str] | None:
    """BUMP_AGENTS as {agent name: runner}, both lower-cased; None (switched off) unless it is a non-empty JSON
    object of strings. Wrangler passes a var written as a JSON object as an object (a JS proxy on Workers), and one
    written as a string as text: both are read."""
    if hasattr(value, "to_py"):
        value = value.to_py()
    if isinstance(value, dict):
        raw = value
    elif isinstance(value, str) and value.strip():
        try:
            raw = json.loads(value)
        except ValueError:
            return None
    else:
        return None
    if not isinstance(raw, dict) or not raw or not all(isinstance(k, str) and isinstance(v, str)
                                                          for k, v in raw.items()):
        return None
    return {k.strip().lower(): v.strip().lower() for k, v in raw.items()}


def get_bump_agents(request) -> dict[str, str] | None:
    """The bump box (issue #30) is off unless BUMP_AGENTS maps agent names to runners. The map is private config, so
    the agents' names stay out of this repo; it decides who gets a nudge on a task with no runner record."""
    override = getattr(request.app.state, "bump_agents", None)
    if override is not None:
        return override
    env = request.scope.get("env")
    return parse_bump_agents(getattr(env, "BUMP_AGENTS", None))


FRONT_DESK = "front-desk"


def get_front_desk(request) -> str:
    """The name of the agent that reads a message about a task nobody has, and hands it on (loopboard#130): FRONT_DESK_AGENT, as
    `waiting_on` writes an agent's name, without `agent:`. Private config, as the agents' names are; unset or not a name, it reads
    as the front desk."""
    override = getattr(request.app.state, "front_desk", None)
    value = override if override is not None else getattr(request.scope.get("env"), "FRONT_DESK_AGENT", None)
    name = value.strip().lower().removeprefix("agent:") if isinstance(value, str) else ""
    return name if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,39}", name) else FRONT_DESK


def parse_paperclip_notes(value) -> frozenset[str]:
    """PAPERCLIP_NOTES as project keys (`DEMO, SHOP`); anything that is not a key names nothing."""
    words = re.split(r"[,\s]+", value) if isinstance(value, str) else []
    return frozenset(w for w in words if re.fullmatch(r"[A-Z][A-Z0-9]{1,9}", w))


def get_paperclip_notes(request) -> frozenset[str]:
    """The projects whose Paperclip tasks take a note (loopboard#72); empty (switched off) unless PAPERCLIP_NOTES
    names some. It needs NUDGE_ENABLED too, the switch of the note box itself. Which projects is private config."""
    override = getattr(request.app.state, "paperclip_notes", None)
    if override is not None:
        return parse_paperclip_notes(override)
    return parse_paperclip_notes(getattr(request.scope.get("env"), "PAPERCLIP_NOTES", None))


def get_paperclip_answers(request) -> frozenset[str]:
    """The projects whose question cards are answered on the board (loopboard#73); empty (switched off) unless
    PAPERCLIP_ANSWERS names some. Its own switch, apart from the notes'. It needs DECISIONS_ANSWER_ENABLED too."""
    override = getattr(request.app.state, "paperclip_answers", None)
    if override is None:
        override = getattr(request.scope.get("env"), "PAPERCLIP_ANSWERS", None)
    return parse_paperclip_notes(override) if get_answer_enabled(request) else frozenset()


def get_plugins(request) -> list[str]:
    """The ids of the plugins that are on (docs/plugins.md); none unless PLUGINS names them."""
    override = getattr(request.app.state, "plugins", None)
    if override is None:
        override = getattr(request.scope.get("env"), "PLUGINS", None)
    return enabled(override, PLUGINS)


def get_obsidian(request) -> tuple[str, str]:
    """(vault, prefix) for wiki note deep links, from OBSIDIAN_VAULT and OBSIDIAN_PREFIX. A blank vault (the
    default) means note links stay plain text; the prefix is the notes' folder inside the vault (e.g. `wiki/`)."""
    override = getattr(request.app.state, "obsidian", None)
    if override is not None:
        return override
    env = request.scope.get("env")

    def var(name):
        v = getattr(env, name, "")
        return v.strip() if isinstance(v, str) else ""

    return var("OBSIDIAN_VAULT"), var("OBSIDIAN_PREFIX")


TOPIC_URL_RE = re.compile(r"https://[A-Za-z0-9.-]+(/[A-Za-z0-9._~-]+)*")


def parse_topic_url(value) -> str:
    """TELEGRAM_TOPIC_URL as the start of a topic link (`https://t.me/c/<chat>`; a topic's thread id is added after a
    slash), or "" when unset or not a plain https URL. The chat is private config, so it stays out of this repo."""
    v = value.strip().rstrip("/") if isinstance(value, str) else ""
    return v if TOPIC_URL_RE.fullmatch(v) else ""


def get_telegram_topic_url(request) -> str:
    """Where a decision's Telegram topic links to (LOOPBOARD-181); "" (no link) unless TELEGRAM_TOPIC_URL is set."""
    override = getattr(request.app.state, "telegram_topic_url", None)
    if override is not None:
        return parse_topic_url(override)
    return parse_topic_url(getattr(request.scope.get("env"), "TELEGRAM_TOPIC_URL", None))


def parse_since(value) -> int | None:
    """EVIDENCE_SINCE as epoch seconds; unset, blank or not a whole number >= 0 is None (every task)."""
    v = (value or "").strip() if isinstance(value, str) else ""
    return int(v) if v.isdigit() else None


def get_evidence_since(request: Request) -> int | None:
    """Tasks created before EVIDENCE_SINCE (epoch seconds) skip the durable evidence rules (tracker, design,
    plan); unset, every open task gets them."""
    override = getattr(request.app.state, "evidence_since", None)
    if override is not None:
        return int(override)
    return parse_since(getattr(request.scope.get("env"), "EVIDENCE_SINCE", None))


def get_format_since(request: Request) -> int | None:
    """Tasks, epics and pull requests created before FORMAT_SINCE (epoch seconds) are not checked against the
    filing format (docs/design-filing-format.md); unset, every open one is."""
    override = getattr(request.app.state, "format_since", None)
    if override is not None:
        return int(override)
    return parse_since(getattr(request.scope.get("env"), "FORMAT_SINCE", None))


def get_verify_sig(request: Request):
    return getattr(request.app.state, "verify_sig", None) or web_crypto_verify


JWKS_REFETCH_SECONDS = 60


async def fetch_certs(team_domain: str) -> dict:
    """Production: fetch team certs (Workers runtime only). Returns kid -> JWK."""
    from pyodide.http import pyfetch

    resp = await pyfetch(f"https://{team_domain}/cdn-cgi/access/certs")
    if not resp.ok:
        raise AuthError("certs fetch failed")
    data = await resp.json()
    return {k["kid"]: k for k in data["keys"]}


async def get_jwks(request: Request, refresh: bool = False) -> dict:
    """kid -> JWK, cached on app.state. Fetches when empty or on refresh; after a
    fetch finishes (success or failure), no new one starts for 60 s (app clock).
    Any fetch/parse failure is an AuthError (401).

    Only plain data is shared between requests, never an in-flight fetch, lock or
    future: Workers cancels a request that awaits something another request resolves
    ("code had hung", Error 1101). So requests arriving on a cold isolate while a
    fetch is in flight each run their own fetch, and the throttle clock starts when
    a fetch finishes, so they don't read the still-empty table through it (401)."""
    state = request.app.state
    if state.jwks and not refresh:
        return state.jwks
    access = get_access(request)
    if access is None:
        return state.jwks
    last = getattr(state, "jwks_attempt_at", None)
    if last is not None and get_now(request) - last < JWKS_REFETCH_SECONDS:
        return state.jwks
    fetch = getattr(state, "fetch_certs", None) or fetch_certs
    try:
        table = await fetch(access.team_domain)
        if not isinstance(table, dict):
            raise AuthError("bad certs")
    except Exception as e:
        state.jwks_attempt_at = get_now(request)
        raise AuthError("certs unavailable") from e
    state.jwks_attempt_at = get_now(request)
    state.jwks = table
    return table
