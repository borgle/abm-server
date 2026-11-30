"""Structured text output: threads and other plain-text channels."""

from __future__ import annotations

import re
from typing import Any

from ..layout import Block
from .base import RenderOutput

_TAG = re.compile(r"<[^>]+>")


def blocks_to_text(blocks: list[Block]) -> str:
    parts: list[str] = []
    for block in blocks:
        if block.type == "image":
            continue
        text = block.text or _TAG.sub("", block.html or "")
        text = text.strip()
        if not text:
            continue
        if block.type == "list_item":
            prefix = f"{block.index}." if block.ordered else "-"
            text = f"{prefix} {text}"
        parts.append(text)
    return "\n\n".join(parts)


def split_posts(text: str, limit: int) -> list[str]:
    """Greedy paragraph packing that never exceeds ``limit`` characters."""

    limit = max(40, limit)
    paragraphs = [part.strip() for part in re.split(r"\n{2,}", text) if part.strip()]
    posts: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > limit:
            cut = paragraph.rfind(" ", 0, limit)
            if cut < limit // 2:
                cut = limit
            chunk, paragraph = paragraph[:cut].strip(), paragraph[cut:].strip()
            if current:
                posts.append(current)
                current = ""
            posts.append(chunk)
        if not paragraph:
            continue
        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= limit:
            current = candidate
        else:
            posts.append(current)
            current = paragraph
    if current:
        posts.append(current)
    return posts or [""]


class StructuredTextRenderer:
    name = "structured_text"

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
        limit = int(options.get("postLimit") or 280)
        tags = [str(tag) for tag in (options.get("tags") or [])][:10]
        body = blocks_to_text(blocks)
        if tags:
            tag_line = " ".join(tag if tag.startswith("#") else f"#{tag}" for tag in tags)
            body = f"{body}\n\n{tag_line}".strip()
        posts = split_posts(body, limit)
        numbered = "\n\n".join(
            f"{index}/{len(posts)}\n{post}" if len(posts) > 1 else post
            for index, post in enumerate(posts, start=1)
        )
        text = f"{title}\n\n{numbered}".strip() if title else numbered
        return RenderOutput(
            renderer=self.name,
            content_type="text/plain; charset=utf-8",
            data=text.encode("utf-8"),
            meta={"posts": posts, "postCount": len(posts), "postLimit": limit},
        )


__all__ = ["StructuredTextRenderer", "blocks_to_text", "split_posts"]
