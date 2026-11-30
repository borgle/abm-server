"""Single-process coordination: the zero-dependency default."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any
from uuid import uuid4

from .base import DisconnectHandler, PeerRoute, ToolHandler


class MemoryCoordinationBackend:
    def __init__(self) -> None:
        self.node_id = f"memory-{uuid4().hex[:12]}"
        self._peers: dict[str, PeerRoute] = {}
        self._windows: dict[str, deque[float]] = defaultdict(deque)
        self._on_tool: ToolHandler | None = None
        self._on_disconnect: DisconnectHandler | None = None

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        self._peers.clear()

    async def register_peer(self, route: PeerRoute) -> None:
        self._peers[route.connection_id] = route

    async def unregister_peer(self, connection_id: str) -> None:
        self._peers.pop(connection_id, None)

    async def lookup(self, identifier: str) -> PeerRoute | None:
        route = self._peers.get(identifier)
        if route is not None:
            return route
        for candidate in self._peers.values():
            if candidate.api_key_id == identifier or candidate.user_id == identifier:
                return candidate
        return None

    def set_handlers(
        self,
        *,
        on_tool: ToolHandler | None = None,
        on_disconnect: DisconnectHandler | None = None,
    ) -> None:
        self._on_tool = on_tool
        self._on_disconnect = on_disconnect

    async def invoke_tool(
        self,
        *,
        connection_id: str | None,
        api_key_id: str | None,
        name: str,
        arguments: dict[str, Any],
        context: dict[str, Any] | None,
        timeout_ms: int | None,
    ) -> dict[str, Any] | None:
        # Everything is local in the single-process backend.
        return None

    async def broadcast_disconnect(self, user_id: str) -> None:
        return None

    async def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        window = self._windows[key]
        cutoff = now - window_seconds
        while window and window[0] <= cutoff:
            window.popleft()
        if len(window) >= limit:
            return False
        window.append(now)
        return True
