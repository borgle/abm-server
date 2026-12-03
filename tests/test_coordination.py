from __future__ import annotations

import pytest

from abm_server.config import Settings
from abm_server.coordination import build_coordination
from abm_server.coordination.base import PeerRoute
from abm_server.coordination.memory import MemoryCoordinationBackend


def test_build_coordination_selects_backend() -> None:
    settings = Settings(bootstrap_admin_email=None, bootstrap_admin_password=None)
    backend = build_coordination(settings)
    assert isinstance(backend, MemoryCoordinationBackend)
    with pytest.raises(ValueError):
        build_coordination(settings.model_copy(update={"coordination_backend": "nope"}))


async def test_memory_backend_peers_and_rate_limit() -> None:
    backend = MemoryCoordinationBackend()
    await backend.start()
    route = PeerRoute("c1", "u1", "k1", backend.node_id)
    await backend.register_peer(route)
    assert await backend.lookup("c1") == route
    assert await backend.lookup("k1") == route
    assert await backend.invoke_tool(
        connection_id="c1", api_key_id=None, name="x", arguments={}, context=None, timeout_ms=1000
    ) is None
    allowed = [await backend.allow("k", limit=2, window_seconds=60) for _ in range(3)]
    assert allowed == [True, True, False]
    await backend.unregister_peer("c1")
    assert await backend.lookup("c1") is None
    await backend.stop()


def test_memory_backend_handlers() -> None:
    backend = MemoryCoordinationBackend()
    seen = {}

    async def on_tool(payload):
        seen["tool"] = payload

    async def on_disconnect(user_id):
        seen["user"] = user_id

    backend.set_handlers(on_tool=on_tool, on_disconnect=on_disconnect)
    assert backend._on_tool is on_tool
    assert backend._on_disconnect is on_disconnect


async def test_gateway_registers_and_unregisters_peers() -> None:
    from abm_server.database import Database
    from abm_server.extension_gateway import ExtensionGateway

    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        bootstrap_admin_email=None,
        bootstrap_admin_password=None,
    )
    database = Database(settings)
    gateway = ExtensionGateway(database, settings)
    backend = MemoryCoordinationBackend()
    gateway.configure_coordination(backend)
    await backend.register_peer(PeerRoute("c9", "u9", "k9", backend.node_id))
    assert await backend.lookup("c9") is not None
    await backend.unregister_peer("c9")


async def test_keyed_lock_pool_reclaims_idle_keys() -> None:
    from abm_server.concurrency import KeyedLockPool

    pool = KeyedLockPool()
    async with pool.hold("tenant-a"):
        assert "tenant-a" in pool._locks
        assert pool._refs["tenant-a"] == 1
    assert "tenant-a" not in pool._locks
    assert "tenant-a" not in pool._refs

    async def holder() -> None:
        async with pool.hold("tenant-b"):
            assert "tenant-b" in pool._locks

    import asyncio

    await asyncio.gather(holder(), holder())
    assert "tenant-b" not in pool._locks
    assert "tenant-b" not in pool._refs
