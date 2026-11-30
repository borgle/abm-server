from __future__ import annotations

import asyncio

from abm_server.creation.layout import parse_blocks
from abm_server.creation.renderers import ALIASES, renderer_names, resolve_renderer
from abm_server.creation.renderers.paged_cards import ASPECTS, dimensions_for
from abm_server.creation.renderers.storyboard import StoryboardRenderer
from abm_server.creation.renderers.structured_text import (
    StructuredTextRenderer,
    blocks_to_text,
    split_posts,
)

MARKDOWN = "# 标题\n\n第一段内容。\n\n第二段内容。"


def test_renderer_aliases_are_kept() -> None:
    assert "paged_cards" in renderer_names()
    assert ALIASES["xhs_cards"] == "paged_cards"
    assert ALIASES["wechat_html"] == "inline_html"
    assert resolve_renderer("xhs_cards").name == "paged_cards"


def test_aspect_dimensions() -> None:
    assert dimensions_for("4:5") == (1080, 1350)
    assert dimensions_for("16:9") == (1920, 1080)
    assert ASPECTS["9:16"] == (1080, 1920)


def test_structured_text_splits_posts() -> None:
    text = "a" * 30 + " " + "b" * 30
    posts = split_posts(text, 40)
    assert len(posts) == 2
    rendered = asyncio.run(
        StructuredTextRenderer().render(
            "标题",
            parse_blocks(MARKDOWN),
            options={"postLimit": 1000},
        )
    )
    assert rendered.content_type.startswith("text/plain")
    assert "标题" in rendered.data.decode()


def test_storyboard_outputs_markdown() -> None:
    rendered = asyncio.run(
        StoryboardRenderer().render("视频", parse_blocks(MARKDOWN), options={"secondsPerBeat": 5})
    )
    body = rendered.data.decode()
    assert "## 场景 1" in body
    assert "0:05" in body
    assert len(rendered.meta["scenes"]) >= 1


def test_blocks_to_text_drops_images() -> None:
    blocks = parse_blocks("![图](https://example.com/a.png)\n\n正文")
    assert "正文" in blocks_to_text(blocks)
