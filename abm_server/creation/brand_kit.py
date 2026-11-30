"""Per-user brand memory applied to drafting, cards and HTML exports."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ApiError
from ..models import CreationBrandKit, User, utcnow

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
FIELDS = (
    "brand_label",
    "accent_color",
    "tone_prompt",
    "xhs_cta_footer",
    "wechat_signature_md",
)
LIMITS = {
    "brand_label": 32,
    "accent_color": 7,
    "tone_prompt": 600,
    "xhs_cta_footer": 300,
    "wechat_signature_md": 1200,
}


def empty_brand_kit() -> dict[str, Any]:
    return {
        "brandLabel": "",
        "accentColor": "",
        "tonePrompt": "",
        "xhsCtaFooter": "",
        "wechatSignatureMd": "",
        "extras": {},
        "updatedAt": None,
    }


def brand_kit_dict(kit: CreationBrandKit | None) -> dict[str, Any]:
    if kit is None:
        return empty_brand_kit()
    return {
        "brandLabel": kit.brand_label or "",
        "accentColor": kit.accent_color or "",
        "tonePrompt": kit.tone_prompt or "",
        "xhsCtaFooter": kit.xhs_cta_footer or "",
        "wechatSignatureMd": kit.wechat_signature_md or "",
        "extras": dict(kit.extras or {}),
        "updatedAt": kit.updated_at.isoformat() if kit.updated_at else None,
    }


async def get_brand_kit(session: AsyncSession, user: User) -> CreationBrandKit | None:
    from sqlalchemy import select

    return await session.scalar(
        select(CreationBrandKit).where(CreationBrandKit.user_id == user.id)
    )


def _clean(payload: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for field in FIELDS:
        if field not in payload:
            continue
        value = payload[field]
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ApiError(422, "ABM_VALIDATION", f"{field} must be a string.")
        value = value.strip()
        if len(value) > LIMITS[field]:
            raise ApiError(
                422,
                "ABM_VALIDATION",
                f"{field} must be at most {LIMITS[field]} characters.",
            )
        if field == "accent_color" and value and not _HEX.match(value):
            raise ApiError(422, "ABM_VALIDATION", "accent_color must be a #RRGGBB value.")
        cleaned[field] = value
    if "extras" in payload:
        extras = payload["extras"] or {}
        if not isinstance(extras, dict):
            raise ApiError(422, "ABM_VALIDATION", "extras must be an object.")
        cleaned["extras"] = extras
    return cleaned


async def upsert_brand_kit(
    session: AsyncSession,
    user: User,
    payload: dict[str, Any],
) -> CreationBrandKit:
    values = _clean(payload)
    kit = await get_brand_kit(session, user)
    if kit is None:
        kit = CreationBrandKit(user_id=user.id, extras={}, created_at=utcnow())
        session.add(kit)
    for field, value in values.items():
        setattr(kit, field, value)
    kit.updated_at = utcnow()
    await session.flush()
    return kit


def brand_overrides(kit: CreationBrandKit | None) -> dict[str, Any]:
    if kit is None:
        return {}
    result: dict[str, Any] = {}
    if kit.brand_label:
        result["brandLabel"] = kit.brand_label
    if kit.accent_color:
        result["accentColor"] = kit.accent_color
    return result


__all__ = [
    "FIELDS",
    "brand_kit_dict",
    "brand_overrides",
    "empty_brand_kit",
    "get_brand_kit",
    "upsert_brand_kit",
]
