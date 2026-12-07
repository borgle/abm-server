"""Redis coordination: cross-pod tool RPC, peer registry and rate limits.

Redis is an optional dependency; importing this module is safe, but ``start``
raises a clear configuration error when the client library is missing.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from typing import Any
from uuid import uuid4

from .base import DisconnectHandler, PeerRoute, RemoteToolError, ToolHandler

logger = logging.getLogger(__name__)


class RedisUnavailable(RuntimeError):
    pass


class RedisCoordinationBackend:
    def __init__(
        self,
        url: str,
        *,
        prefix: str = "abm",
        channel: str = "abm:coordination",
        node_id: str | None = None,
    ) -> None:
        if not url:
            raise ValueError("ABM_REDIS_URL is required for the redis coordination backend.")
        self.url = url
        self.prefix = prefix.rstrip(":") or "abm"
        self.channel = channel or "abm:coordination"
        self.node_id = node_id or f"node-{uuid4().hex[:12]}"
        self._redis: Any = None
        self._listener: asyncio.Task[None] | None = None
        self._peers: dict[str, PeerRoute] = {}
        self._on_tool: ToolHandler | None = None
        self._on_disconnect: DisconnectHandler | None = None

    @property
    def peers_key(self) -> str:
        return f"{self.prefix}:peers"

    @property
    def node_channel(self) -> str:
        return f"{self.channel}:node:{self.node_id}"

    @property
    def events_channel(self) -> str:
        return f"{self.channel}:events"

    @property
    def peer_by_key_prefix(self) -> str:
        return f"{self.prefix}:peer_by_key"

    @property
    def peer_by_user_prefix(self) -> str:
        return f"{self.prefix}:peer_by_user"

    def _peer_by_key(self, api_key_id: str) -> str:
        return f"{self.peer_by_key_prefix}:{api_key_id}"

    def _peer_by_user(self, user_id: str) -> str:
        return f"{self.peer_by_user_prefix}:{user_id}"

    async def _remember_route(self, payload: dict[str, str], encoded: str) -> None:
        assert self._redis is not None
        async with self._redis.pipeline(transaction=False) as pipe:
            pipe.hset(self.peers_key, payload["connectionId"], encoded)
            pipe.expire(self.peers_key, 3600)
            if payload.get("apiKeyId"):
                key = self._peer_by_key(payload["apiKeyId"])
                pipe.set(key, encoded, ex=3600)
            if payload.get("userId"):
                key = self._peer_by_user(payload["userId"])
                pipe.set(key, encoded, ex=3600)
            await pipe.execute()

    async def _touch_route(self, encoded: str) -> None:
        assert self._redis is not None
        try:
            data = json.loads(encoded)
        except (TypeError, ValueError):
            return
        keys = [self.peers_key]
        if data.get("apiKeyId"):
            keys.append(self._peer_by_key(str(data["apiKeyId"])))
        if data.get("userId"):
            keys.append(self._peer_by_user(str(data["userId"])))
        for key in keys:
            await self._redis.expire(key, 3600)

    async def start(self) -> None:
        try:
            from redis.asyncio import from_url
        except ModuleNotFoundError as exc:  # pragma: no cover - optional dependency
            raise RedisUnavailable(
                "Install the cluster extra (redis>=5) to use ABM_COORDINATION_BACKEND=redis."
            ) from exc
        self._redis = from_url(self.url, decode_responses=True)
        await self._redis.ping()
        self._listener = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        for connection_id in list(self._peers):
            await self.unregister_peer(connection_id)
        if self._listener is not None:
            self._listener.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._listener
            self._listener = None
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    async def register_peer(self, route: PeerRoute) -> None:
        self._peers[route.connection_id] = route
        if self._redis is None:
            return
        payload = {
            "connectionId": route.connection_id,
            "userId": route.user_id,
            "apiKeyId": route.api_key_id,
            "nodeId": self.node_id,
        }
        await self._remember_route(payload, json.dumps(payload))

    async def unregister_peer(self, connection_id: str) -> None:
        route = self._peers.pop(connection_id, None)
        if self._redis is not None:
            if route is None:
                raw = await self._redis.hget(self.peers_key, connection_id)
                if raw:
                    route = self._route(raw)
            await self._redis.hdel(self.peers_key, connection_id)
            if route is not None:
                for key in (
                    self._peer_by_key(route.api_key_id) if route.api_key_id else "",
                    self._peer_by_user(route.user_id) if route.user_id else "",
                ):
                    if not key:
                        continue
                    current = await self._redis.get(key)
                    if current and self._route(current).connection_id == connection_id:
                        await self._redis.delete(key)

    async def lookup(self, identifier: str) -> PeerRoute | None:
        local = self._peers.get(identifier)
        if local is not None:
            return local
        if self._redis is None:
            return None
        raw = await self._redis.hget(self.peers_key, identifier)
        if not raw:
            raw = await self._redis.get(self._peer_by_key(identifier))
        if not raw:
            raw = await self._redis.get(self._peer_by_user(identifier))
        if raw:
            await self._touch_route(raw)
            return self._route(raw)
        for candidate in await self._redis.hvals(self.peers_key):
            try:
                data = json.loads(candidate)
            except (TypeError, ValueError):
                continue
            if identifier in {data.get("apiKeyId"), data.get("userId")}:
                await self._touch_route(candidate)
                return self._route(candidate)
        return None

    def _route(self, raw: str) -> PeerRoute:
        data = json.loads(raw)
        return PeerRoute(
            connection_id=str(data.get("connectionId") or ""),
            user_id=str(data.get("userId") or ""),
            api_key_id=str(data.get("apiKeyId") or ""),
            node_id=str(data.get("nodeId") or ""),
        )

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
        if self._redis is None:
            return None
        identifier = connection_id or api_key_id or ""
        route = await self.lookup(identifier)
        if route is None or route.node_id == self.node_id:
            return None
        request_id = uuid4().hex
        timeout = max(1.0, (timeout_ms or 30_000) / 1000)
        message = {
            "type": "tool.invoke",
            "requestId": request_id,
            "connectionId": route.connection_id,
            "name": name,
            "arguments": arguments,
            "context": context or {},
            "timeoutMs": timeout_ms,
        }
        await self._redis.publish(self._node_channel(route.node_id), json.dumps(message))
        try:
            popped = await self._redis.blpop(
                f"{self.channel}:rpc:{request_id}", timeout=int(timeout) + 1
            )
        except Exception as exc:  # pragma: no cover - transport failure
            raise RemoteToolError("ABM_COORDINATION_ERROR", str(exc)) from exc
        if not popped:
            raise RemoteToolError(
                "ABM_TOOL_TIMEOUT",
                f"Remote tool {name} did not return within {int(timeout * 1000)}ms.",
            )
        payload = json.loads(popped[1])
        if payload.get("status") == "ok" and isinstance(payload.get("result"), dict):
            return payload["result"]
        error = payload.get("error") or {}
        raise RemoteToolError(
            str(error.get("code") or "ABM_TOOL_EXECUTION_FAILED"),
            str(error.get("message") or "Remote tool execution failed."),
        )

    async def acquire_lock(self, key: str, ttl_ms: int = 10000) -> str | None:
        if self._redis is None:
            return None
        token = uuid4().hex
        acquired = await self._redis.set(key, token, nx=True, px=max(1, int(ttl_ms)))
        return token if acquired else None

    async def release_lock(self, key: str, token: str) -> bool:
        if self._redis is None or not token:
            return False
        script = (
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end"
        )
        released = await self._redis.eval(script, 1, key, token)
        return bool(released)

    def _node_channel(self, node_id: str) -> str:
        return f"{self.channel}:node:{node_id}"

    async def broadcast_disconnect(self, user_id: str) -> None:
        if self._redis is not None:
            await self._redis.publish(
                self.events_channel, json.dumps({"type": "disconnect", "userId": user_id})
            )

    async def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        if self._redis is None:
            return True
        now = time.time()
        redis_key = f"{self.channel}:rate:{key}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(redis_key, 0, now - window_seconds)
            pipe.zcard(redis_key)
            pipe.zadd(redis_key, {f"{now}:{uuid4().hex}": now})
            pipe.expire(redis_key, window_seconds + 1)
            results = await pipe.execute()
        return int(results[1]) < limit

    async def _listen(self) -> None:
        assert self._redis is not None
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(self.node_channel, self.events_channel)
        try:
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if not message:
                    await asyncio.sleep(0.05)
                    continue
                try:
                    data = json.loads(message["data"])
                except (TypeError, ValueError):
                    continue
                await self._handle(data)
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - keep the listener alive
            logger.exception("Redis coordination listener failed")
        finally:
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe(self.node_channel, self.events_channel)
                await pubsub.aclose()

    async def _handle(self, data: dict[str, Any]) -> None:
        if data.get("type") == "disconnect":
            user_id = str(data.get("userId") or "")
            if user_id and self._on_disconnect is not None:
                await self._on_disconnect(user_id)
            return
        if data.get("type") != "tool.invoke" or self._on_tool is None:
            return
        request_id = str(data.get("requestId") or "")
        if not request_id:
            return
        try:
            result = await self._on_tool(
                connection_id=str(data.get("connectionId") or ""),
                name=str(data.get("name") or ""),
                arguments=data.get("arguments") or {},
                context=data.get("context") or {},
                timeout_ms=data.get("timeoutMs"),
            )
            payload = {"status": "ok", "result": result}
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller
            payload = {
                "status": "error",
                "error": {
                    "code": str(getattr(exc, "code", "ABM_TOOL_EXECUTION_FAILED")),
                    "message": str(exc),
                },
            }
        key = f"{self.channel}:rpc:{request_id}"
        assert self._redis is not None
        await self._redis.rpush(key, json.dumps(payload))
        await self._redis.expire(key, 60)
