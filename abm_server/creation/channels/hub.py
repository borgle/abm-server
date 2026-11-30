"""Channel import/export and persistence helpers.

Built-in presets are code; user channels live in ``creation_channels``. These
helpers merge both layers and keep the manifest JSON as the source of truth for
export/import round-trips.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...errors import ApiError, QuotaExceededError
from ...models import CreationChannel, User, utcnow
from .manifest import ChannelManifest, ChannelValidationError
from .registry import get_registry

EXPORT_SCHEMA = "abm.channel/1"
MAX_MANIFEST_BYTES = 64 * 1024


def _normalize(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("schema") not in (None, EXPORT_SCHEMA):
        raise ApiError(422, "ABM_VALIDATION", "Unsupported channel schema version.")
    return payload


def manifest_from_row(row: CreationChannel) -> ChannelManifest:
    data = dict(row.manifest or {})
    data.setdefault("id", row.slug)
    data.setdefault("name", row.name)
    data.setdefault("description", row.description)
    try:
        manifest = ChannelManifest.from_dict(data)
    except ChannelValidationError as exc:  # keep stored data readable
        raise ApiError(422, "ABM_CHANNEL_INVALID", str(exc)) from exc
    return manifest


def public_channel(manifest: ChannelManifest, *, custom: bool = False) -> dict[str, Any]:
    payload = manifest.to_dict()
    payload["custom"] = custom
    payload["enabled"] = True
    return payload


async def _user_channel(
    session: AsyncSession,
    user_id: str,
    channel_id: str,
) -> CreationChannel | None:
    return await session.scalar(
        select(CreationChannel).where(
            CreationChannel.user_id == user_id,
            CreationChannel.slug == channel_id,
        )
    )


async def list_channels(
    session: AsyncSession,
    user: User,
    *,
    include_disabled: bool = False,
) -> list[dict[str, Any]]:
    registry = get_registry()
    items = [public_channel(item, custom=False) for item in registry.list(builtin=True)]
    query = select(CreationChannel).where(CreationChannel.user_id == user.id)
    if not include_disabled:
        query = query.where(CreationChannel.enabled.is_(True))
    rows = await session.scalars(query.order_by(CreationChannel.created_at.asc()))
    for row in rows:
        manifest = manifest_from_row(row)
        payload = public_channel(manifest, custom=True)
        payload["enabled"] = row.enabled
        payload["recordId"] = row.id
        items.append(payload)
    return items


async def resolve_channel(
    session: AsyncSession,
    user: User,
    channel_id: str,
) -> ChannelManifest:
    registry = get_registry()
    manifest = registry.get(channel_id)
    if manifest is not None:
        return manifest
    row = await _user_channel(session, user.id, registry.resolve_id(channel_id))
    if row is None or not row.enabled:
        raise ApiError(422, "ABM_CHANNEL_UNKNOWN", f"Unknown channel {channel_id!r}.")
    return manifest_from_row(row)


async def custom_channel_count(session: AsyncSession, user_id: str) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(CreationChannel)
        .where(CreationChannel.user_id == user_id)
    )
    return int(count or 0)


async def assert_custom_channel_capacity(
    session: AsyncSession,
    user: User,
    settings: Any,
) -> None:
    """Reject a new custom channel when the plan limit is already used."""

    from ...spi import plugin_for_settings

    if settings is None:
        return
    limit = await plugin_for_settings(settings).custom_channels_limit(session, user)
    if limit is None:
        return
    used = await custom_channel_count(session, user.id)
    if used >= int(limit):
        raise QuotaExceededError("custom_channels", int(limit), used)


async def create_channel(
    session: AsyncSession,
    user: User,
    payload: dict[str, Any],
    *,
    settings: Any = None,
) -> CreationChannel:
    data = _normalize(dict(payload))
    try:
        manifest = ChannelManifest.from_dict(data)
    except ChannelValidationError as exc:
        raise ApiError(422, "ABM_VALIDATION", str(exc)) from exc
    if get_registry().get(manifest.id) is not None:
        raise ApiError(
            409,
            "ABM_CHANNEL_ID_RESERVED",
            "Channel id is reserved by a built-in preset.",
        )
    existing = await _user_channel(session, user.id, manifest.id)
    if existing is not None:
        raise ApiError(409, "ABM_CHANNEL_EXISTS", "Channel already exists.")
    await assert_custom_channel_capacity(session, user, settings)
    encoded = json.dumps(manifest.to_dict(), ensure_ascii=False)
    if len(encoded.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise ApiError(413, "ABM_CHANNEL_TOO_LARGE", "Channel manifest is too large.")
    row = CreationChannel(
        user_id=user.id,
        slug=manifest.id,
        name=manifest.name,
        description=manifest.description,
        manifest=manifest.to_dict(),
        enabled=True,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    await session.flush()
    return row


async def update_channel(
    session: AsyncSession,
    user: User,
    channel_id: str,
    payload: dict[str, Any],
) -> CreationChannel:
    registry = get_registry()
    if registry.get(channel_id) is not None:
        raise ApiError(409, "ABM_CHANNEL_BUILTIN", "Built-in channels are read-only.")
    row = await _user_channel(session, user.id, registry.resolve_id(channel_id))
    if row is None:
        raise ApiError(404, "ABM_NOT_FOUND", "Channel not found.")
    data = _normalize(dict(payload))
    data["id"] = row.slug
    try:
        manifest = ChannelManifest.from_dict(data)
    except ChannelValidationError as exc:
        raise ApiError(422, "ABM_VALIDATION", str(exc)) from exc
    row.name = manifest.name
    row.description = manifest.description
    row.manifest = manifest.to_dict()
    if "enabled" in payload:
        row.enabled = bool(payload["enabled"])
    row.updated_at = utcnow()
    await session.flush()
    return row


async def delete_channel(
    session: AsyncSession,
    user: User,
    channel_id: str,
) -> None:
    registry = get_registry()
    if registry.get(channel_id) is not None:
        raise ApiError(409, "ABM_CHANNEL_BUILTIN", "Built-in channels are read-only.")
    row = await _user_channel(session, user.id, registry.resolve_id(channel_id))
    if row is None:
        raise ApiError(404, "ABM_NOT_FOUND", "Channel not found.")
    await session.delete(row)
    await session.flush()


async def export_channel(session: AsyncSession, user: User, channel_id: str) -> dict[str, Any]:
    manifest = await resolve_channel(session, user, channel_id)
    payload = manifest.to_dict()
    payload["schema"] = EXPORT_SCHEMA
    return payload


async def import_channel(
    session: AsyncSession,
    user: User,
    payload: dict[str, Any],
    *,
    overwrite: bool = False,
    settings: Any = None,
) -> CreationChannel:
    data = _normalize(dict(payload))
    registry = get_registry()
    manifest_id = str(data.get("id") or "").strip().lower()
    if registry.get(manifest_id) is not None:
        raise ApiError(
            409,
            "ABM_CHANNEL_ID_RESERVED",
            "Channel id is reserved by a built-in preset.",
        )
    existing = await _user_channel(session, user.id, manifest_id)
    if existing is not None and not overwrite:
        raise ApiError(409, "ABM_CHANNEL_EXISTS", "Channel already exists.")
    if existing is not None:
        return await update_channel(session, user, manifest_id, data)
    return await create_channel(session, user, data, settings=settings)


async def user_manifests(session: AsyncSession, user: User) -> list[ChannelManifest]:
    rows = await session.scalars(
        select(CreationChannel).where(
            CreationChannel.user_id == user.id,
            CreationChannel.enabled.is_(True),
        )
    )
    return [manifest_from_row(row) for row in rows]


__all__ = [
    "EXPORT_SCHEMA",
    "assert_custom_channel_capacity",
    "custom_channel_count",
    "create_channel",
    "delete_channel",
    "export_channel",
    "import_channel",
    "list_channels",
    "manifest_from_row",
    "public_channel",
    "resolve_channel",
    "update_channel",
    "user_manifests",
]
