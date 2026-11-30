"""Paged visual cards for any aspect ratio (3:4, 4:5, 1:1, 16:9, 9:16)."""

from __future__ import annotations

from typing import Any

from ..layout import Block
from ..render import CardDocument, render_cards, xhs_styles
from .base import RenderOutput

ASPECTS = {
    "3:4": (1080, 1440),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
}


def dimensions_for(
    aspect: str | None, *, width: int = 1080, height: int = 1440
) -> tuple[int, int]:
    if aspect in ASPECTS:
        return ASPECTS[aspect]
    return width, height


class PagedCardsRenderer:
    name = "paged_cards"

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
        width, height = dimensions_for(options.get("aspect"), width=width, height=height)
        styles = xhs_styles()
        style = style_id or str(options.get("styleId") or "") or "xhs-paper"
        if style not in styles:
            style = "xhs-paper"
        document = CardDocument(
            title=title,
            subtitle=str(options.get("subtitle") or ""),
            blocks=blocks,
            style_id=style,
            include_cover=bool(options.get("includeCover", True)),
            show_page_number=bool(options.get("showPageNumber", True)),
            cover_image=str(options.get("coverImage") or ""),
            brand_label=brand_label,
            width=width,
            height=height,
            css_vars=dict(css_vars or {}),
        )
        pages = await render_cards(
            document,
            no_sandbox=bool(options.get("noSandbox", False)),
            concurrency=options.get("concurrency"),
        )
        return RenderOutput(
            renderer=self.name,
            content_type="image/png",
            pages=pages,
            meta={"style": style, "width": width, "height": height, "pages": len(pages)},
        )


__all__ = ["ASPECTS", "PagedCardsRenderer", "dimensions_for"]
