"""Guard: workspace templates must not hardcode Chinese outside i18n hooks.

Every user-visible string in the workspace shell has to go through
``data-i18n`` / ``data-i18n-placeholder`` / ``data-i18n-aria-label`` so the
language switch actually switches. This walks the templates and reports any
Chinese text node that no i18n hook covers.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "abm_server" / "web" / "templates"
SCANNED = ("admin_workspace.html", "workspace.html", "console_workspace.html", "admin_config.html")

CJK = re.compile(r"[\u4e00-\u9fa5]")
I18N_ATTRS = ("data-i18n", "data-i18n-placeholder", "data-i18n-aria-label")
VOID = {"input", "br", "img", "hr", "meta", "link", "use", "path", "circle", "rect", "source"}
# Language names are written in their own language on purpose.
ALLOWED = {"中文", "语言", "Language / 语言"}


class _Scanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._covered: list[bool] = []
        self.hits: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID:
            return
        names = {name for name, _ in attrs}
        parent = self._covered[-1] if self._covered else False
        self._covered.append(parent or any(attr in names for attr in I18N_ATTRS))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        return

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID or not self._covered:
            return
        self._covered.pop()

    def handle_data(self, data: str) -> None:
        if self._covered and self._covered[-1]:
            return
        text = " ".join(data.split())
        if text and CJK.search(text) and text not in ALLOWED:
            self.hits.append(text[:80])


def _scan(name: str) -> list[str]:
    scanner = _Scanner()
    scanner.feed((TEMPLATES / name).read_text(encoding="utf-8"))
    return scanner.hits


def test_workspace_templates_have_no_hardcoded_chinese() -> None:
    offenders = {name: hits for name in SCANNED if (hits := _scan(name))}
    assert not offenders, offenders
