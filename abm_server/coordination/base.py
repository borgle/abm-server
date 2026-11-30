"""Coordination backend contract shared by single-node and multi-node setups."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

ToolHandler = Any
DisconnectHandler = Any


class RemoteToolError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class PeerRoute:
    connection_id: str
    user_id: str
    api_key_id: str
    node_id: str


class CoordinationBackend(Protocol):
    node_id: str

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def register_peer(self, route: PeerRoute) -> None: ...

    async def unregister_peer(self, connection_id: str) -> None: ...

    async def lookup(self, identifier: str) -> PeerRoute | None: ...

    def set_handlers(
        self,
        *,
        on_tool: ToolHandler | None = None,
        on_disconnect: DisconnectHandler | None = None,
    ) -> None: ...

    async def invoke_tool(
        self,
        *,
        connection_id: str | None,
        api_key_id: str | None,
        name: str,
        arguments: dict[str, Any],
        context: dict[str, Any] | None,
        timeout_ms: int | None,
    ) -> dict[str, Any] | None: ...

    async def broadcast_disconnect(self, user_id: str) -> None: ...

    async def allow(self, key: str, *, limit: int, window_seconds: int) -> bool: ...
