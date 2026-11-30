"""Inline-styled HTML for rich text editors (WeChat, Zhihu, newsletters)."""

from __future__ import annotations

from typing import Any

from ..layout import Block, render_wechat, wechat_themes
from .base import RenderOutput


class InlineHtmlRenderer:
    name = "inline_html"

    async def render(
        self,
        title: str,
        blocks: list[Block],
        *,
        style_id: str = "",
        options: dict[str, Any] | None = None,
        width: int = 1080,
        height: int = 1440,
        css_vars: dict[str, str] | None = None,
        brand_label: str = "ABM",
    ) -> RenderOutput:
        options = options or {}
        themes = wechat_themes()
        style = style_id or str(options.get("styleId") or "") or "default"
        if style not in themes:
            style = "default"
        document, images = render_wechat(title, blocks, style_id=style)
        return RenderOutput(
            renderer=self.name,
            content_type="text/html; charset=utf-8",
            data=document.encode("utf-8"),
            files=images,
            meta={"style": style},
        )


__all__ = ["InlineHtmlRenderer"]
