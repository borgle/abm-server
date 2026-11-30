"""Generic renderers with alias compatibility for the legacy targets."""

from __future__ import annotations

from .base import Renderer, RenderOutput
from .inline_html import InlineHtmlRenderer
from .paged_cards import ASPECTS, PagedCardsRenderer, dimensions_for
from .storyboard import StoryboardRenderer
from .structured_text import StructuredTextRenderer, split_posts

_RENDERERS: dict[str, Renderer] = {
    "paged_cards": PagedCardsRenderer(),
    "inline_html": InlineHtmlRenderer(),
    "structured_text": StructuredTextRenderer(),
    "storyboard_script": StoryboardRenderer(),
}

ALIASES = {
    "xhs_cards": "paged_cards",
    "wechat_html": "inline_html",
}


def resolve_renderer(name: str) -> Renderer | None:
    key = ALIASES.get(name, name)
    return _RENDERERS.get(key)


def renderer_names() -> set[str]:
    return set(_RENDERERS)


__all__ = [
    "ALIASES",
    "ASPECTS",
    "InlineHtmlRenderer",
    "PagedCardsRenderer",
    "RenderOutput",
    "Renderer",
    "StoryboardRenderer",
    "StructuredTextRenderer",
    "dimensions_for",
    "renderer_names",
    "resolve_renderer",
    "split_posts",
]
