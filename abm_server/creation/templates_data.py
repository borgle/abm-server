"""Static workflow templates for the creation workspace.

Templates stay in code for the first release. They describe steps and a single
prefill action so the UI can open the right page without creating anything on
its own.
"""

from __future__ import annotations

from typing import Any

CATEGORIES = [
    {"id": "research", "name": "检索", "description": "从关键词到可用来源。"},
    {"id": "compose", "name": "创作", "description": "从主稿到平台变体。"},
    {"id": "publish", "name": "发布", "description": "发布前检查与填充。"},
    {"id": "assets", "name": "资产维护", "description": "整理素材与历史版本。"},
]

TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "compose-dual-xhs-wechat",
        "category": "compose",
        "name": "长文双生：公众号 ↔ 小红书卡片",
        "description": (
            "粘贴一篇 Markdown 长文、复盘或播客逐字稿，"
            "一键转成小红书 3:4 视觉卡片与公众号内联排版。"
        ),
        "platforms": ["xiaohongshu", "wechat"],
        "steps": ["粘贴长文母稿", "转译小红书笔记", "零成本渲染 3:4 卡片", "填入双平台草稿箱"],
        "inputs": ["asset"],
        "action": {
            "kind": "asset",
            "title": "长文拆解：未命名干货",
            "platform": "xiaohongshu",
        },
    },
    {
        "id": "compose-xhs-rewrite",
        "category": "compose",
        "name": "小红书干货卡片改写",
        "description": (
            "把主稿改写成一条小红书图文笔记，标题控制在 20 字内，自动匹配 1080×1440 代码渲染卡片。"
        ),
        "platforms": ["xiaohongshu"],
        "steps": ["选择或粘贴主稿", "生成 20 字内标题", "拆分为分点短段", "导出 1080×1440 卡片"],
        "inputs": ["asset"],
        "action": {
            "kind": "asset",
            "title": "小红书笔记：未命名选题",
            "platform": "xiaohongshu",
        },
    },
    {
        "id": "compose-wechat-deep",
        "category": "compose",
        "name": "公众号深度长文排版",
        "description": (
            "把散乱笔记整理为结构清晰的公众号长文，"
            "生成带内联 CSS 样式的 HTML，直接粘贴或自动填入后台。"
        ),
        "platforms": ["wechat"],
        "steps": [
            "输入核心观点与素材",
            "生成分节小标题长文",
            "选择公众号排版主题",
            "填入公众号编辑器",
        ],
        "inputs": ["asset"],
        "action": {
            "kind": "asset",
            "title": "公众号长文：未命名专栏",
            "platform": "wechat",
        },
    },
    {
        "id": "research-xhs-topic",
        "category": "research",
        "name": "小红书选题调研",
        "description": "用已登录浏览器检索小红书笔记，观察高赞标题与互动结构。",
        "platforms": ["xiaohongshu"],
        "steps": ["确认登录状态", "检索对标笔记", "记录标题与互动", "加入素材库生成"],
        "inputs": ["keywords"],
        "action": {
            "kind": "radar",
            "keywords": ["独立开发"],
            "engines": ["xiaohongshu"],
            "depth": "quick",
        },
    },
    {
        "id": "research-competitor",
        "category": "research",
        "name": "深度资料检索",
        "description": "四个搜索引擎并行检索，保留可引用的公开来源。",
        "platforms": ["master"],
        "steps": ["填写关键词", "四个引擎检索", "筛选来源", "加入素材库"],
        "inputs": ["keywords"],
        "action": {
            "kind": "radar",
            "keywords": ["AI 工作流"],
            "engines": ["bing", "baidu", "duckduckgo", "google"],
            "depth": "standard",
        },
    },
    {
        "id": "publish-check",
        "category": "publish",
        "name": "小红书 + 公众号半自动填入",
        "description": (
            "在本地已登录 Chrome 打开平台发布页，"
            "自动上传卡片图并填入标题正文，最后一步由你确认点击。"
        ),
        "platforms": ["xiaohongshu", "wechat"],
        "steps": [
            "选择定稿资产",
            "渲染小红书卡片/公众号 HTML",
            "自动填入本地浏览器",
            "人工确认并点击发布",
        ],
        "inputs": ["asset"],
        "action": {"kind": "assets"},
    },
    {
        "id": "assets-dedupe",
        "category": "assets",
        "name": "素材去重与合并",
        "description": "按规范 URL 与内容指纹清理重复来源。",
        "platforms": ["master"],
        "steps": ["打开素材库", "按域名筛选", "比较指纹", "删除重复"],
        "inputs": ["sources"],
        "action": {"kind": "library"},
    },
]


def template_list() -> list[dict[str, Any]]:
    return [dict(item) for item in TEMPLATES]


__all__ = ["CATEGORIES", "TEMPLATES", "template_list"]
