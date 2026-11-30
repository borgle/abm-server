"""Distributed coordination backends for the extension gateway."""

from __future__ import annotations

from ..config import Settings
from .base import CoordinationBackend, PeerRoute, RemoteToolError
from .memory import MemoryCoordinationBackend


def build_coordination(settings: Settings) -> CoordinationBackend:
    backend = (settings.coordination_backend or "memory").strip().lower()
    if backend in {"", "memory", "local", "single"}:
        return MemoryCoordinationBackend()
    if backend == "redis":
        from .redis import RedisCoordinationBackend

        return RedisCoordinationBackend(
            settings.redis_url,
            prefix=settings.redis_prefix,
            channel=settings.coordination_channel,
        )
    raise ValueError(f"Unknown coordination backend: {settings.coordination_backend}")


__all__ = [
    "CoordinationBackend",
    "MemoryCoordinationBackend",
    "PeerRoute",
    "RemoteToolError",
    "build_coordination",
]
