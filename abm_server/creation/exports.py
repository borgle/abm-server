"""Exports for paged cards, inline HTML, threads and storyboards."""

from __future__ import annotations

import base64
import re
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..admin.creation_config import load_config
from ..config import Settings
from ..errors import ApiError
from ..models import (
    CreationAsset,
    CreationAssetVersion,
    CreationExport,
    CreationMedia,
    User,
    utcnow,
)
from ..observability import METRICS
from ..quotas import quota_policy
from ..spi import plugin_for_settings
from ..storage import ObjectStorage, digest, export_key, media_key
from .brand_kit import brand_overrides, get_brand_kit
from .channels import resolve_channel
from .layout import parse_blocks, wechat_themes
from .media import storage_used
from .render import xhs_styles
from .renderers import resolve_renderer

LEGACY_TARGETS = {"wechat_html", "xhs_cards"}
TARGETS = {
    "wechat_html",
    "xhs_cards",
    "paged_cards",
    "inline_html",
    "structured_text",
    "storyboard_script",
}
TARGET_ALIASES = {"wechat_html": "inline_html", "xhs_cards": "paged_cards"}
ACCESS_TARGETS = {"paged_cards": "xhs_cards", "inline_html": "wechat_html"}


def available_styles() -> dict[str, set[str]]:
    cards = {"default", *xhs_styles()}
    wechat = set(wechat_themes())
    return {
        "wechat": set(wechat),
        "wechat_html": set(wechat),
        "inline_html": set(wechat),
        "xhs_cards": set(cards),
        "paged_cards": set(cards),
        "structured_text": set(),
        "storyboard_script": set(),
    }


STYLES = available_styles()

_MEDIA_REF = re.compile(r"/api/v1/creation/media/([0-9a-fA-F-]{36})/file")


def _mime_suffix(mime: str) -> str:
    return {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/webp": "webp",
        "image/gif": "gif",
    }.get(mime, "bin")


async def _current_version(session: AsyncSession, asset: CreationAsset) -> CreationAssetVersion:
    if not asset.current_version_id:
        raise ApiError(
            409,
            "ABM_CREATION_EMPTY_ASSET",
            "This asset has no saved version to export.",
            retryable=False,
            action="save_version",
        )
    version = await session.get(CreationAssetVersion, asset.current_version_id)
    if version is None or version.asset_id != asset.id:
        raise ApiError(404, "ABM_NOT_FOUND", "Asset version not found.")
    return version


async def _media_for_src(
    session: AsyncSession,
    storage: ObjectStorage,
    user_id: str,
    src: str,
) -> tuple[bytes, str] | None:
    match = _MEDIA_REF.search(src or "")
    if not match:
        return None
    media = await session.get(CreationMedia, match.group(1))
    if media is None or media.user_id != user_id or not media.storage_key:
        return None
    return await storage.get(media.storage_key), media.mime


async def _cover_data_uri(
    session: AsyncSession,
    storage: ObjectStorage,
    user_id: str,
    asset_id: str,
) -> str:
    cover = await session.scalar(
        select(CreationMedia)
        .where(
            CreationMedia.user_id == user_id,
            CreationMedia.asset_id == asset_id,
            CreationMedia.role == "cover",
            CreationMedia.trashed_at.is_(None),
        )
        .order_by(CreationMedia.created_at.desc())
        .limit(1)
    )
    if cover is None:
        return ""
    data = await storage.get(cover.storage_key)
    return f"data:{cover.mime};base64,{base64.b64encode(data).decode('ascii')}"


async def _inline_images(
    session: AsyncSession,
    storage: ObjectStorage,
    user_id: str,
    blocks,
) -> None:
    for block in blocks:
        if block.type != "image" or not block.src:
            continue
        local = await _media_for_src(session, storage, user_id, block.src)
        if local is not None:
            data, mime = local
            block.src = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


async def _store_pages(
    session: AsyncSession,
    storage: ObjectStorage,
    user,
    asset: CreationAsset,
    version: CreationAssetVersion,
    export: CreationExport,
    pages: list[bytes],
    *,
    style: str,
    width: int,
    height: int,
    platform: str,
) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for page, shot in enumerate(pages, start=1):
        sha = digest(shot)
        existing = await session.scalar(
            select(CreationMedia).where(
                CreationMedia.user_id == user.id,
                CreationMedia.sha256 == sha,
                CreationMedia.trashed_at.is_(None),
            )
        )
        if existing is not None:
            files.append({"page": page, "mediaId": existing.id})
            continue
        key = media_key(user.id, sha, "png")
        stored = await storage.put(key, shot, content_type="image/png")
        media = CreationMedia(
            user_id=user.id,
            project_id=asset.project_id,
            asset_id=asset.id,
            asset_version_id=version.id,
            kind="card",
            platform=platform,
            role="rendered",
            status="ready",
            prompt="",
            provider_id=None,
            model=f"layout:{style}",
            width=width,
            height=height,
            mime="image/png",
            storage_key=stored.key,
            bytes=stored.size,
            sha256=sha,
            meta={"style": style, "page": page},
        )
        session.add(media)
        await session.flush()
        files.append({"page": page, "mediaId": media.id})
    return files


async def create_export(
    session: AsyncSession,
    settings: Settings,
    storage: ObjectStorage,
    user: User,
    asset: CreationAsset,
    *,
    target: str,
    style_id: str = "default",
    options: dict[str, Any] | None = None,
) -> CreationExport:
    if target not in TARGETS:
        raise ApiError(422, "ABM_VALIDATION", "Unknown export target.")
    options = dict(options or {})
    renderer_name = TARGET_ALIASES.get(target, target)
    renderer = resolve_renderer(renderer_name)
    if renderer is None:
        raise ApiError(422, "ABM_VALIDATION", "Unknown export target.")

    plugin = plugin_for_settings(settings)
    hosted = (settings.edition or "hosted").strip().lower() != "single"
    kit = await get_brand_kit(session, user)
    overrides = brand_overrides(kit)
    requested_brand = options.get("brandLabel") or overrides.get("brandLabel")
    if hosted:
        brand_label = plugin.resolve_brand_label(user, requested_brand)
    else:
        brand_label = str(requested_brand or "ABM").strip()[:32] or "ABM"

    channel = None
    channel_id = options.get("channelId") or options.get("channel")
    if channel_id:
        channel = await resolve_channel(session, user, str(channel_id))
        renderer_name = channel.render.renderer
        renderer = resolve_renderer(renderer_name)
        if renderer is None:
            raise ApiError(422, "ABM_CHANNEL_INVALID", "Channel renderer is unavailable.")
        style_id = style_id if style_id not in ("", "default") else channel.render.theme
        options = {
            **channel.render.options,
            **options,
            "channelId": channel.id,
        }

    access_target = ACCESS_TARGETS.get(renderer_name, target)
    if hosted:
        plugin.check_theme_access(user, target=access_target, style_id=style_id)
    styles = available_styles().get(access_target, set())

    version = await _current_version(session, asset)
    config = await load_config(session)
    limits = await quota_policy(settings).limits(session, user, config)
    limit = limits.storage_bytes
    used = await storage_used(session, user.id)

    blocks = parse_blocks(version.content_md)
    if not blocks:
        raise ApiError(
            409,
            "ABM_CREATION_EMPTY_ASSET",
            "This asset has no content to export.",
            retryable=False,
            action="edit",
        )

    include_kit = bool(options.pop("includeBrandKit", True))
    if include_kit and kit is not None:
        if renderer_name == "paged_cards" and kit.xhs_cta_footer:
            blocks.extend(parse_blocks(kit.xhs_cta_footer))
        elif renderer_name == "inline_html" and kit.wechat_signature_md:
            blocks.extend(parse_blocks(kit.wechat_signature_md))
    await _inline_images(session, storage, user.id, blocks)

    export = CreationExport(
        user_id=user.id,
        asset_id=asset.id,
        asset_version_id=version.id,
        target=target,
        style_id=style_id,
        status="pending",
        options=options,
        files=[],
        created_at=utcnow(),
    )
    session.add(export)
    await session.flush()

    expires_at = utcnow().replace(microsecond=0)
    export.expires_at = expires_at + timedelta(days=max(1, settings.export_retention_days))

    width = channel.render.width if channel is not None else 1080
    height = channel.render.height if channel is not None else 1440
    render_options = {
        **options,
        "subtitle": str(options.get("subtitle") or ""),
        "includeCover": bool(options.get("includeCover", True)),
        "showPageNumber": bool(options.get("showPageNumber", True)),
        "noSandbox": settings.render_no_sandbox,
        "concurrency": settings.render_concurrency,
    }
    if renderer_name == "paged_cards":
        render_options["coverImage"] = await _cover_data_uri(
            session, storage, user.id, asset.id
        )
    css_vars = {}
    if overrides.get("accentColor"):
        css_vars["accent"] = overrides["accentColor"]

    started = time.perf_counter()
    output = await renderer.render(
        asset.title,
        blocks,
        style_id=style_id if style_id in styles else "",
        options=render_options,
        width=width,
        height=height,
        css_vars=css_vars,
        brand_label=brand_label,
    )

    METRICS.observe(
        "abm_render_duration",
        time.perf_counter() - started,
        labels={"renderer": renderer_name},
    )
    if renderer_name == "paged_cards":
        shots = output.pages
        if not shots:
            raise ApiError(
                502,
                "ABM_CREATION_RENDER_UNAVAILABLE",
                "The renderer produced no cards.",
                retryable=True,
                action="retry",
            )
        total = sum(len(shot) for shot in shots)
        if limit and used + total > limit:
            raise ApiError(
                413,
                "ABM_CREATION_STORAGE_FULL",
                "The asset storage for this plan is full.",
                retryable=False,
                action="upgrade",
            )
        style = str(output.meta.get("style") or style_id or "xhs-paper")
        export.files = await _store_pages(
            session,
            storage,
            user,
            asset,
            version,
            export,
            shots,
            style=style,
            width=int(output.meta.get("width") or width),
            height=int(output.meta.get("height") or height),
            platform=(
                channel.id
                if channel is not None
                else (asset.master_platform or "xiaohongshu")
            ),
        )
        export.file_bytes = total
        export.status = "ready"
        return export

    payload = output.data or b""
    if limit and used + len(payload) > limit:
        raise ApiError(
            413,
            "ABM_CREATION_STORAGE_FULL",
            "The asset storage for this plan is full.",
            retryable=False,
            action="upgrade",
        )
    suffix = "html"
    if output.content_type.startswith("text/markdown"):
        suffix = "md"
    elif output.content_type.startswith("text/plain"):
        suffix = "txt"
    key = export_key(user.id, export.id, f"export.{suffix}")
    stored = await storage.put(key, payload, content_type=output.content_type)
    export.file_key = stored.key
    export.file_bytes = stored.size
    export.files = [
        {"index": item.get("index"), "src": item.get("src"), "alt": item.get("alt")}
        for item in output.files
    ]
    export.options = {**export.options, "renderer": renderer_name}
    export.status = "ready"
    return export


def export_dict(export: CreationExport, *, base_url: str = "") -> dict[str, Any]:
    prefix = base_url.rstrip("/")
    files = []
    for item in export.files or []:
        if item.get("mediaId"):
            files.append(
                {
                    "page": item.get("page"),
                    "mediaId": item["mediaId"],
                    "url": f"{prefix}/api/v1/creation/media/{item['mediaId']}/file",
                }
            )
        else:
            files.append(
                {"index": item.get("index"), "src": item.get("src"), "alt": item.get("alt")}
            )
    return {
        "id": export.id,
        "assetId": export.asset_id,
        "assetVersionId": export.asset_version_id,
        "target": export.target,
        "styleId": export.style_id,
        "status": export.status,
        "files": files,
        "downloadUrl": f"{prefix}/api/v1/creation/exports/{export.id}/file",
        "errorCode": export.error_code,
        "errorMessage": export.error_message,
        "createdAt": export.created_at.isoformat(),
        "expiresAt": export.expires_at.isoformat() if export.expires_at else None,
    }
