"""Renderer contract shared by cards, HTML, threads and storyboards."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ..layout import Block


@dataclass(slots=True)
class RenderOutput:
    """One rendered artifact.

    ``data`` holds a single html/text payload; ``pages`` holds ordered image
    bytes for card renderers; ``files`` lists image references that were
    inlined into HTML (index/src/alt).
    """

    renderer: str
    content_type: str
    data: bytes | None = None
    pages: list[bytes] = field(default_factory=list)
    files: list[dict[str, str]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def byte_size(self) -> int:
        if self.data is not None:
            return len(self.data)
        return sum(len(page) for page in self.pages)


class Renderer(Protocol):
    name: str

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
    ) -> RenderOutput: ...


__all__ = ["RenderOutput", "Renderer"]
