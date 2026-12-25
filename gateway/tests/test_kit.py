"""The gateway passes every gateway check of the contract kit, and the example connector works against it. Here on the
database's stand-in; scripts/acceptance-gateway.sh does the same on the real local Workers."""
import asyncio
import threading

import pytest
from contract_kit import checks, gateway_checks
from contract_kit.standin import Server

from tests.world import World


@pytest.fixture
def served():
    world = World()
    world.gdb._conn.execute("update sources set source = case source when 'desk' then 'main' else 'other' end")
    world.gdb._conn.execute("update keys set source = case source when 'desk' then 'main' else 'other' end")
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    server = Server(lambda m, p, h, raw: asyncio.run_coroutine_threadsafe(world.kit(m, p, h, raw), loop).result(30))
    yield world, server
    server.close()
    loop.call_soon_threadsafe(loop.stop)


@pytest.mark.parametrize("check", gateway_checks.CHECKS, ids=lambda c: c.__name__)
def test_gateway_check(served, check):
    _, server = served
    keys = {"main": "kit-key", "second": "kit-key-2", "other": "kit-other-key"}
    [r] = checks.run((check,), lambda: gateway_checks.Kit(server.url, server.url + "/kit", keys))
    assert r.outcome == "pass", r.why
