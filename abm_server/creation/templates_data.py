"""Static workflow templates for the creation workspace.

Templates stay in code for the first release. They describe steps and a single
prefill action so the UI can open the right page without creating anything on
its own.

Every user-facing string carries an English twin (``nameEn``, ``descriptionEn``,
``stepsEn``, ``action.titleEn``, ``action.keywordsEn``). The browser picks the
field that matches the active language, so switching languages never needs a
refetch. Keep both sides in sync when you add a template.
"""

from __future__ import annotations

from typing import Any

CATEGORIES = [
    {
        "id": "research",
        "name": "检索",
        "nameEn": "Research",
        "description": "从关键词到可用来源。",
        "descriptionEn": "From keywords to usable sources.",
    },
    {
        "id": "compose",
        "name": "创作",
        "nameEn": "Compose",
        "description": "从主稿到平台变体。",
        "descriptionEn": "From master draft to platform variants.",
    },
    {
        "id": "publish",
        "name": "发布",
        "nameEn": "Publish",
        "description": "发布前检查与填充。",
        "descriptionEn": "Pre-flight checks and autofill.",
    },
    {
        "id": "assets",
        "name": "资产维护",
        "nameEn": "Asset upkeep",
        "description": "整理素材与历史版本。",
        "descriptionEn": "Organize sources and version history.",
    },
]

TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "compose-dual-xhs-wechat",
        "category": "compose",
        "name": "长文双生：公众号 ↔ 小红书卡片",
        "nameEn": "Long-form twins: WeChat ↔ Xiaohongshu cards",
        "description": (
            "粘贴一篇 Markdown 长文、复盘或播客逐字稿，"
            "一键转成小红书 3:4 视觉卡片与公众号内联排版。"
        ),
        "descriptionEn": (
            "Paste a Markdown long read, retrospective or podcast transcript and turn it into "
            "Xiaohongshu 3:4 visual cards plus an inline WeChat layout in one step."
        ),
        "platforms": ["xiaohongshu", "wechat"],
        "steps": ["粘贴长文母稿", "转译小红书笔记", "零成本渲染 3:4 卡片", "填入双平台草稿箱"],
        "stepsEn": [
            "Paste the master draft",
            "Rewrite it as Xiaohongshu notes",
            "Render 3:4 cards at no extra cost",
            "Fill both platform draft boxes",
        ],
        "inputs": ["asset"],
        "action": {
            "kind": "asset",
            "title": "长文拆解：未命名干货",
            "titleEn": "Long read breakdown: untitled",
            "platform": "xiaohongshu",
        },
    },
    {
        "id": "compose-xhs-rewrite",
        "category": "compose",
        "name": "小红书干货卡片改写",
        "nameEn": "Xiaohongshu card rewrite",
        "description": (
            "把主稿改写成一条小红书图文笔记，标题控制在 20 字内，自动匹配 1080×1440 代码渲染卡片。"
        ),
        "descriptionEn": (
            "Rewrite the master draft into one Xiaohongshu image note with a title under 20 "
            "characters, and render a matching 1080×1440 card."
        ),
        "platforms": ["xiaohongshu"],
        "steps": ["选择或粘贴主稿", "生成 20 字内标题", "拆分为分点短段", "导出 1080×1440 卡片"],
        "stepsEn": [
            "Pick or paste a master draft",
            "Generate a title under 20 characters",
            "Split it into short bulleted paragraphs",
            "Export 1080×1440 cards",
        ],
        "inputs": ["asset"],
        "action": {
            "kind": "asset",
            "title": "小红书笔记：未命名选题",
            "titleEn": "Xiaohongshu note: untitled topic",
            "platform": "xiaohongshu",
        },
    },
    {
        "id": "compose-wechat-deep",
        "category": "compose",
        "name": "公众号深度长文排版",
        "nameEn": "WeChat deep-dive layout",
        "description": (
            "把散乱笔记整理为结构清晰的公众号长文，"
            "生成带内联 CSS 样式的 HTML，直接粘贴或自动填入后台。"
        ),
        "descriptionEn": (
            "Turn scattered notes into a structured WeChat long read, rendered as HTML with "
            "inline CSS that you can paste or autofill into the editor."
        ),
        "platforms": ["wechat"],
        "steps": [
            "输入核心观点与素材",
            "生成分节小标题长文",
            "选择公众号排版主题",
            "填入公众号编辑器",
        ],
        "stepsEn": [
            "Enter the core argument and sources",
            "Generate a sectioned long read",
            "Pick a WeChat layout theme",
            "Fill the WeChat editor",
        ],
        "inputs": ["asset"],
        "action": {
            "kind": "asset",
            "title": "公众号长文：未命名专栏",
            "titleEn": "WeChat long read: untitled column",
            "platform": "wechat",
        },
    },
    {
        "id": "research-xhs-topic",
        "category": "research",
        "name": "小红书选题调研",
        "nameEn": "Xiaohongshu topic research",
        "description": "用已登录浏览器检索小红书笔记，观察高赞标题与互动结构。",
        "descriptionEn": (
            "Search Xiaohongshu notes through your signed-in browser and study the "
            "highest-liked titles and how their engagement is structured."
        ),
        "platforms": ["xiaohongshu"],
        "steps": ["确认登录状态", "检索对标笔记", "记录标题与互动", "加入素材库生成"],
        "stepsEn": [
            "Confirm the browser is signed in",
            "Search benchmark notes",
            "Record titles and engagement",
            "Add them to sources and generate",
        ],
        "inputs": ["keywords"],
        "action": {
            "kind": "radar",
            "keywords": ["独立开发"],
            "keywordsEn": ["indie hacking"],
            "engines": ["xiaohongshu"],
            "depth": "quick",
        },
    },
    {
        "id": "research-competitor",
        "category": "research",
        "name": "深度资料检索",
        "nameEn": "Deep source research",
        "description": "四个搜索引擎并行检索，保留可引用的公开来源。",
        "descriptionEn": (
            "Run four search engines in parallel and keep public sources you can cite."
        ),
        "platforms": ["master"],
        "steps": ["填写关键词", "四个引擎检索", "筛选来源", "加入素材库"],
        "stepsEn": [
            "Enter keywords",
            "Search with four engines",
            "Filter the results",
            "Add them to sources",
        ],
        "inputs": ["keywords"],
        "action": {
            "kind": "radar",
            "keywords": ["AI 工作流"],
            "keywordsEn": ["ai workflow"],
            "engines": ["bing", "baidu", "duckduckgo", "google"],
            "depth": "standard",
        },
    },
    {
        "id": "publish-check",
        "category": "publish",
        "name": "小红书 + 公众号半自动填入",
        "nameEn": "Xiaohongshu + WeChat semi-auto fill",
        "description": (
            "在本地已登录 Chrome 打开平台发布页，"
            "自动上传卡片图并填入标题正文，最后一步由你确认点击。"
        ),
        "descriptionEn": (
            "Open the platform editor in your signed-in local Chrome, upload the cards and "
            "fill title and body automatically; you confirm the final click."
        ),
        "platforms": ["xiaohongshu", "wechat"],
        "steps": [
            "选择定稿资产",
            "渲染小红书卡片/公众号 HTML",
            "自动填入本地浏览器",
            "人工确认并点击发布",
        ],
        "stepsEn": [
            "Choose the final asset",
            "Render Xiaohongshu cards / WeChat HTML",
            "Autofill the local browser",
            "Confirm and click publish yourself",
        ],
        "inputs": ["asset"],
        "action": {"kind": "assets"},
    },
    {
        "id": "assets-dedupe",
        "category": "assets",
        "name": "素材去重与合并",
        "nameEn": "Source dedupe and merge",
        "description": "按规范 URL 与内容指纹清理重复来源。",
        "descriptionEn": "Clean duplicate sources by canonical URL and content fingerprint.",
        "platforms": ["master"],
        "steps": ["打开素材库", "按域名筛选", "比较指纹", "删除重复"],
        "stepsEn": [
            "Open the source library",
            "Filter by domain",
            "Compare fingerprints",
            "Delete the duplicates",
        ],
        "inputs": ["sources"],
        "action": {"kind": "library"},
    },
]


def template_list() -> list[dict[str, Any]]:
    return [dict(item) for item in TEMPLATES]


__all__ = ["CATEGORIES", "TEMPLATES", "template_list"]
