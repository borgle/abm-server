"""In-process registry for built-in and user channel manifests."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

from ...errors import ApiError
from .manifest import ChannelManifest, ChannelValidationError
from .presets import ALIASES, BUILTIN_PRESETS


class ChannelRegistry:
    """Lookup table keyed by channel id, with built-ins always available."""

    def __init__(self, presets: list[ChannelManifest] | None = None) -> None:
        self._channels: dict[str, ChannelManifest] = {}
        for manifest in presets if presets is not None else BUILTIN_PRESETS:
            self.register(manifest, replace=True)

    def register(self, manifest: ChannelManifest, *, replace: bool = False) -> ChannelManifest:
        manifest.validate()
        existing = self._channels.get(manifest.id)
        if existing is not None and existing.builtin and not manifest.builtin:
            raise ApiError(
                409,
                "ABM_CHANNEL_ID_RESERVED",
                "Channel id is reserved by a built-in preset.",
            )
        if existing is not None and not replace:
            raise ApiError(409, "ABM_CHANNEL_EXISTS", "Channel already exists.")
        self._channels[manifest.id] = manifest
        return manifest

    def remove(self, channel_id: str) -> None:
        manifest = self._channels.get(channel_id)
        if manifest is None:
            raise ApiError(404, "ABM_NOT_FOUND", "Channel not found.")
        if manifest.builtin:
            raise ApiError(409, "ABM_CHANNEL_BUILTIN", "Built-in channels cannot be removed.")
        del self._channels[channel_id]

    def resolve_id(self, channel_id: str) -> str:
        key = (channel_id or "").strip().lower()
        return ALIASES.get(key, key)

    def get(self, channel_id: str) -> ChannelManifest | None:
        return self._channels.get(self.resolve_id(channel_id))

    def require(self, channel_id: str) -> ChannelManifest:
        manifest = self.get(channel_id)
        if manifest is None:
            raise ApiError(422, "ABM_CHANNEL_UNKNOWN", f"Unknown channel {channel_id!r}.")
        return manifest

    def list(self, *, builtin: bool | None = None) -> list[ChannelManifest]:
        items = sorted(self._channels.values(), key=lambda item: (not item.builtin, item.id))
        if builtin is None:
            return items
        return [item for item in items if item.builtin is builtin]

    def ids(self) -> set[str]:
        return set(self._channels)

    def snapshot(self) -> MappingProxyType[str, ChannelManifest]:
        return MappingProxyType(dict(self._channels))


_REGISTRY = ChannelRegistry()


def get_registry() -> ChannelRegistry:
    return _REGISTRY


def reset_registry(presets: list[ChannelManifest] | None = None) -> ChannelRegistry:
    """Rebuild the global registry (tests and long-running reloads)."""

    global _REGISTRY
    _REGISTRY = ChannelRegistry(presets)
    return _REGISTRY


def manifest_or_error(data: dict[str, Any], *, builtin: bool = False) -> ChannelManifest:
    try:
        return ChannelManifest.from_dict(data, builtin=builtin)
    except ChannelValidationError as exc:
        raise ApiError(422, "ABM_VALIDATION", str(exc)) from exc


__all__ = [
    "ChannelRegistry",
    "get_registry",
    "manifest_or_error",
    "reset_registry",
]
