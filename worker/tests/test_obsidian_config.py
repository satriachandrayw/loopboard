import json
import re
from pathlib import Path

from tests.test_auth import add_token, bearer

ROOT = Path(__file__).resolve().parents[2]


async def health(client_for, app, repo):
    t = await add_token(repo, name="bot", scopes="read")
    async with client_for(app) as c:
        return (await c.get("/api/health", headers=bearer(t))).json()


async def test_health_carries_empty_obsidian_config_by_default(make_app, client_for):
    app, repo = make_app()
    body = await health(client_for, app, repo)
    assert body["obsidian_vault"] == "" and body["obsidian_prefix"] == ""


async def test_health_carries_the_configured_obsidian_vault_and_prefix(make_app, client_for):
    app, repo = make_app(obsidian=("team-notes", "wiki/"))
    body = await health(client_for, app, repo)
    assert body["obsidian_vault"] == "team-notes" and body["obsidian_prefix"] == "wiki/"


async def test_obsidian_config_is_read_from_the_worker_vars(make_app, client_for):
    from loopboard.app import get_obsidian

    class Env:
        OBSIDIAN_VAULT = " my vault "
        OBSIDIAN_PREFIX = "wiki/"

    class Req:
        class app:
            class state:
                obsidian = None

        scope = {"env": Env()}

    assert get_obsidian(Req()) == ("my vault", "wiki/")
    Req.scope = {"env": object()}
    assert get_obsidian(Req()) == ("", "")


def test_wrangler_config_ships_the_obsidian_vars_empty():
    text = (ROOT / "worker" / "wrangler.jsonc").read_text()
    vars_line = re.search(r'"vars":\s*(\{[^}]*\})', text).group(1)
    v = json.loads(vars_line)
    assert v["OBSIDIAN_VAULT"] == "" and v["OBSIDIAN_PREFIX"] == ""


def test_install_doc_names_the_obsidian_vars():
    doc = (ROOT / "docs" / "install.md").read_text()
    assert "OBSIDIAN_VAULT" in doc and "OBSIDIAN_PREFIX" in doc
