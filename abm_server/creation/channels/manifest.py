"""Declarative channel packages.

A channel is data, not code: a ``ChannelManifest`` declares the content limits,
which renderer produces the artifact, and the browser playbook that fills the
platform editor. Built-in presets live next to the open-core code; users can add
their own manifests through the API without shipping Python.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

_SLUG = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
RENDERERS = ("paged_cards", "inline_html", "structured_text", "storyboard_script")
ACTIONS = (
    "navigate",
    "set_files",
    "inject_script",
    "fill",
    "clipboard",
    "wait",
)


class ChannelValidationError(ValueError):
    """Raised when an imported channel manifest is malformed."""


def validate_http_url(value: str) -> str:
    """Allow only absolute http(s) URLs; reject javascript/file/data schemes."""

    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ChannelValidationError("entry_url must be a valid http/https URL")
    return value


def _int(value: Any, default: int, *, minimum: int = 0, maximum: int = 100_000) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


@dataclass(slots=True)
class ContentSpec:
    platform: str = "generic"
    title_max: int = 64
    body_max: int = 5000
    tags_max: int = 10
    supports_images: bool = True
    supports_html: bool = False
    lang: str = "zh"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ContentSpec:
        data = data or {}
        return cls(
            platform=str(data.get("platform") or "generic")[:64],
            title_max=_int(data.get("titleMax", data.get("title_max")), 64, minimum=1),
            body_max=_int(data.get("bodyMax", data.get("body_max")), 5000, minimum=1),
            tags_max=_int(data.get("tagsMax", data.get("tags_max")), 10),
            supports_images=bool(data.get("supportsImages", data.get("supports_images", True))),
            supports_html=bool(data.get("supportsHtml", data.get("supports_html", False))),
            lang=str(data.get("lang") or "zh")[:16],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "titleMax": self.title_max,
            "bodyMax": self.body_max,
            "tagsMax": self.tags_max,
            "supportsImages": self.supports_images,
            "supportsHtml": self.supports_html,
            "lang": self.lang,
        }


@dataclass(slots=True)
class RenderSpec:
    renderer: str = "paged_cards"
    width: int = 1080
    height: int = 1440
    theme: str = ""
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> RenderSpec:
        data = data or {}
        renderer = str(data.get("renderer") or "paged_cards")
        if renderer not in RENDERERS:
            raise ChannelValidationError(f"Unknown renderer {renderer!r}.")
        return cls(
            renderer=renderer,
            width=_int(data.get("width"), 1080, minimum=64, maximum=8192),
            height=_int(data.get("height"), 1440, minimum=64, maximum=8192),
            theme=str(data.get("theme") or "")[:64],
            options=dict(data.get("options") or {}),
        )

    def aspect_ratio(self) -> str:
        from math import gcd

        divisor = gcd(self.width, self.height) or 1
        return f"{self.width // divisor}:{self.height // divisor}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "renderer": self.renderer,
            "width": self.width,
            "height": self.height,
            "aspectRatio": self.aspect_ratio(),
            "theme": self.theme,
            "options": self.options,
        }


@dataclass(slots=True)
class PlaybookStep:
    action: str
    selector: str = ""
    script: str = ""
    value: str = ""
    timeout_ms: int = 12_000
    optional: bool = True
    wait_ms: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlaybookStep:
        if not isinstance(data, dict):
            raise ChannelValidationError("Playbook steps must be objects.")
        action = str(data.get("action") or "")
        if action not in ACTIONS:
            raise ChannelValidationError(f"Unknown playbook action {action!r}.")
        return cls(
            action=action,
            selector=str(data.get("selector") or "")[:512],
            script=str(data.get("script") or "")[:20_000],
            value=str(data.get("value") or "")[:512],
            timeout_ms=_int(data.get("timeoutMs", data.get("timeout_ms")), 12_000, minimum=1),
            optional=bool(data.get("optional", True)),
            wait_ms=_int(data.get("waitMs", data.get("wait_ms")), 0),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "selector": self.selector,
            "script": self.script,
            "value": self.value,
            "timeoutMs": self.timeout_ms,
            "optional": self.optional,
            "waitMs": self.wait_ms,
        }


@dataclass(slots=True)
class PublishPlaybook:
    editor_url: str = ""
    steps: list[PlaybookStep] = field(default_factory=list)
    clipboard_fallback: bool = True
    success_selectors: list[str] = field(default_factory=list)

    def validate(self) -> None:
        validate_http_url(self.editor_url)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PublishPlaybook:
        data = data or {}
        raw_steps = data.get("steps") or []
        if not isinstance(raw_steps, list):
            raise ChannelValidationError("publish.steps must be a list.")
        playbook = cls(
            editor_url=str(data.get("editorUrl", data.get("editor_url")) or "")[:1024],
            steps=[PlaybookStep.from_dict(item) for item in raw_steps],
            clipboard_fallback=bool(
                data.get("clipboardFallback", data.get("clipboard_fallback", True))
            ),
            success_selectors=[
                str(item)[:512]
                for item in (data.get("successSelectors", data.get("success_selectors")) or [])
            ],
        )
        playbook.validate()
        return playbook

    def to_dict(self) -> dict[str, Any]:
        return {
            "editorUrl": self.editor_url,
            "steps": [step.to_dict() for step in self.steps],
            "clipboardFallback": self.clipboard_fallback,
            "successSelectors": list(self.success_selectors),
        }


@dataclass(slots=True)
class ChannelManifest:
    id: str
    name: str
    description: str = ""
    content: ContentSpec = field(default_factory=ContentSpec)
    render: RenderSpec = field(default_factory=RenderSpec)
    publish: PublishPlaybook = field(default_factory=PublishPlaybook)
    builtin: bool = False
    version: int = 1
    label_key: str = ""

    def validate(self) -> None:
        if not _SLUG.match(self.id or ""):
            raise ChannelValidationError(
                "Channel id must be 2-64 lowercase letters, digits or underscores."
            )
        if not self.name.strip():
            raise ChannelValidationError("Channel name is required.")
        if self.render.renderer not in RENDERERS:
            raise ChannelValidationError(f"Unknown renderer {self.render.renderer!r}.")
        self.publish.validate()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "builtin": self.builtin,
            "version": self.version,
            "labelKey": self.label_key,
            "content": self.content.to_dict(),
            "render": self.render.to_dict(),
            "publish": self.publish.to_dict(),
            "schema": "abm.channel/1",
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, builtin: bool = False) -> ChannelManifest:
        if not isinstance(data, dict):
            raise ChannelValidationError("Channel manifest must be a JSON object.")
        manifest = cls(
            id=str(data.get("id") or "").strip().lower(),
            name=str(data.get("name") or "").strip(),
            description=str(data.get("description") or "")[:500],
            content=ContentSpec.from_dict(data.get("content")),
            render=RenderSpec.from_dict(data.get("render")),
            publish=PublishPlaybook.from_dict(data.get("publish")),
            builtin=builtin,
            version=_int(data.get("version"), 1, minimum=1),
            label_key=str(data.get("labelKey") or data.get("label_key") or "")[:120],
        )
        manifest.validate()
        return manifest


__all__ = [
    "ACTIONS",
    "RENDERERS",
    "ChannelManifest",
    "ChannelValidationError",
    "ContentSpec",
    "PlaybookStep",
    "PublishPlaybook",
    "RenderSpec",
    "validate_http_url",
]
