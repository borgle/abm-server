"""Guard: creation templates and prompts stay bilingual.

Both the template library (served to the console) and the compose prompts ship a
Chinese and an English side. These tests keep the two sides in step so the
language switch never falls back to Chinese copy.
"""

from __future__ import annotations

import re

from abm_server.creation import compose
from abm_server.creation.templates_data import CATEGORIES, TEMPLATES


def test_categories_carry_both_languages() -> None:
    for category in CATEGORIES:
        assert category["name"], category["id"]
        assert category["nameEn"], category["id"]
        assert category["description"] and category["descriptionEn"], category["id"]


def test_every_template_carries_both_languages() -> None:
    missing = [
        item["id"] for item in TEMPLATES if not (item.get("nameEn") and item.get("descriptionEn"))
    ]
    assert not missing, missing


def test_template_steps_match_between_languages() -> None:
    for item in TEMPLATES:
        assert len(item["steps"]) == len(item.get("stepsEn", [])), item["id"]
        assert all(step.strip() for step in item["stepsEn"]), item["id"]


def test_asset_actions_localize_the_prefill_title() -> None:
    asset_actions = [item for item in TEMPLATES if item.get("action", {}).get("kind") == "asset"]
    assert asset_actions
    for item in asset_actions:
        assert item["action"].get("titleEn"), item["id"]


def test_radar_actions_localize_the_prefill_keywords() -> None:
    radar_actions = [item for item in TEMPLATES if item.get("action", {}).get("kind") == "radar"]
    assert radar_actions
    for item in radar_actions:
        assert item["action"].get("keywordsEn"), item["id"]


def test_every_platform_style_has_english_copy() -> None:
    for platform, style in compose.PLATFORM_STYLES.items():
        assert style.get("labelEn"), platform
        assert style.get("styleEn"), platform


def _messages(text: str) -> list[dict[str, str]]:
    source = compose.SourceMaterial(
        id="s1",
        title="Title",
        url="https://example.com/post",
        author="Ada",
        published_at="2026-01-01",
        fetched_at="2026-01-01",
        excerpt=text[:200],
        text=text,
    )
    return compose.build_messages(platform="master", brief={"goal": "explain"}, sources=[source])


def test_english_material_gets_an_english_prompt() -> None:
    messages = _messages("A long English article about browser automation and how agents drive it.")
    assert messages[0]["content"] == compose.SYSTEM_PROMPT_EN
    assert "Target platform:" in messages[1]["content"]
    assert "User brief:" in messages[1]["content"]


def test_chinese_material_gets_a_chinese_prompt() -> None:
    messages = _messages("一篇关于浏览器自动化与智能体协作的中文长文，讲述如何把标签页交给模型。")
    assert messages[0]["content"] == compose.SYSTEM_PROMPT
    assert "目标平台：" in messages[1]["content"]


def test_prompt_language_prefers_explicit_override() -> None:
    source = compose.SourceMaterial(
        id="s1",
        title="中文标题",
        url="abm://master",
        author=None,
        published_at=None,
        fetched_at=None,
        excerpt="中文正文",
        text="中文正文内容",
    )
    messages = compose.build_messages(
        platform="xiaohongshu", brief={}, sources=[source], language="en"
    )
    assert messages[0]["content"] == compose.SYSTEM_PROMPT_EN


def _i18n_keys() -> tuple[set[str], set[str]]:
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "abm_server" / "web" / "static" / "workspace-i18n.js"
    ).read_text()

    def block(language: str) -> str:
        marker = f"  {language}: {{"
        start = source.index(marker)
        index = source.index("{", start)
        depth = 0
        for offset, char in enumerate(source[index:], start=index):
            depth += char == "{"
            depth -= char == "}"
            if depth == 0:
                return source[index : offset + 1]
        raise AssertionError(f"unterminated {language} block")

    keys = {}
    for language in ("zh", "en"):
        found = set(re.findall(r'"([\w.]+)":', block(language)))
        assert found, language
        keys[language] = found
    return keys["zh"], keys["en"]


def test_platform_and_publish_keys_exist_in_both_languages() -> None:
    zh, en = _i18n_keys()
    from abm_server.creation.publish import PUBLISH_TARGETS
    from abm_server.creation.service import PLATFORMS

    required = {style["nameKey"] for style in PLATFORMS}
    required |= {target["labelKey"] for target in PUBLISH_TARGETS.values()}
    assert required <= zh, sorted(required - zh)
    assert required <= en, sorted(required - en)
