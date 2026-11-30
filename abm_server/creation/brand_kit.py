"""Per-user brand memory applied to drafting, cards and HTML exports."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ApiError
from ..models import CreationBrandKit, User, utcnow

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_FUNC_COLOR = re.compile(r"^(?:rgb|rgba|hsl|hsla)\([0-9.,%\s/+-]{3,64}\)$", re.IGNORECASE)
_COLOR_NAME = re.compile(r"^[a-zA-Z]{3,24}$")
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


def sanitize_css_color(value: str | None) -> str | None:
    """Return a safe CSS color literal, or ``None`` for anything else."""

    if value is None:
        return None
    candidate = str(value).strip()
    if not candidate or len(candidate) > 64:
        return None
    if _HEX.match(candidate) or _FUNC_COLOR.match(candidate) or _COLOR_NAME.match(candidate):
        return candidate
    return None


def _safe_color(value: str) -> str:
    return sanitize_css_color(value) or ""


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
        "accentColor": _safe_color(kit.accent_color or ""),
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
        if field == "accent_color" and value:
            sanitized = sanitize_css_color(value)
            if sanitized is None:
                raise ApiError(422, "ABM_VALIDATION", "accent_color must be a valid CSS color.")
            value = sanitized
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
    accent = sanitize_css_color(kit.accent_color)
    if accent:
        result["accentColor"] = accent
    return result


__all__ = [
    "FIELDS",
    "brand_kit_dict",
    "brand_overrides",
    "empty_brand_kit",
    "get_brand_kit",
    "sanitize_css_color",
    "upsert_brand_kit",
]
