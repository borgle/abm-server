"""Storyboard / voice-over scripts for short video channels."""

from __future__ import annotations

import html
import re
from typing import Any

from ..layout import Block
from .base import RenderOutput
from .structured_text import blocks_to_text

_BEATS = {
    "heading": "画面",
    "paragraph": "口播",
    "quote": "字幕",
    "list_item": "要点",
}


class StoryboardRenderer:
    name = "storyboard_script"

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
        seconds = max(2, int(options.get("secondsPerBeat") or 6))
        lines = [f"# {title}", ""]
        scenes: list[dict[str, Any]] = []
        index = 0
        for block in blocks:
            text = (block.text or "").strip()
            if not text and block.html:
                text = html.unescape(re.sub(r"<[^>]+>", "", block.html)).strip()
            if not text and block.type != "image":
                continue
            index += 1
            beat = _BEATS.get(block.type, "旁白")
            if block.type == "image":
                text = block.alt or "空镜"
            start = (index - 1) * seconds
            end = start + seconds
            scenes.append(
                {
                    "index": index,
                    "beat": beat,
                    "text": text,
                    "start": f"{start // 60:02d}:{start % 60:02d}",
                    "end": f"{end // 60:02d}:{end % 60:02d}",
                }
            )
            lines.extend(
                [
                    (
                        f"## 场景 {index} · "
                        f"{start // 60:02d}:{start % 60:02d}-"
                        f"{end // 60:02d}:{end % 60:02d}"
                    ),
                    f"- {beat}：{text}",
                    "",
                ]
            )
        if not scenes:
            lines.append(blocks_to_text(blocks) or "（空脚本）")
        lines.extend(["---", f"品牌：{brand_label}", f"总时长：约 {index * seconds} 秒"])
        return RenderOutput(
            renderer=self.name,
            content_type="text/markdown; charset=utf-8",
            data="\n".join(lines).encode("utf-8"),
            meta={"scenes": scenes, "seconds": index * seconds},
        )


__all__ = ["StoryboardRenderer"]
