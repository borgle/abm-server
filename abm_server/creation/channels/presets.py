"""Built-in channel presets shipped with the open core."""

from __future__ import annotations

from .manifest import (
    ChannelManifest,
    ContentSpec,
    PlaybookStep,
    PublishPlaybook,
    RenderSpec,
)

XHS_EDITOR = "https://creator.xiaohongshu.com/publish/publish?target=image"
WECHAT_EDITOR = "https://mp.weixin.qq.com/"
ZHIHU_EDITOR = "https://zhuanlan.zhihu.com/write"
SHIPINHAO_EDITOR = "https://channels.weixin.qq.com/platform/post/create"
X_EDITOR = "https://x.com/compose/post"
LINKEDIN_EDITOR = "https://www.linkedin.com/feed/?shareActive=true"
NEWSLETTER_EDITOR = "https://www.substack.com/publish/post"


def _builtin(
    *,
    id: str,
    name: str,
    description: str,
    content: ContentSpec,
    render: RenderSpec,
    publish: PublishPlaybook,
) -> ChannelManifest:
    manifest = ChannelManifest(
        id=id,
        name=name,
        description=description,
        content=content,
        render=render,
        publish=publish,
        builtin=True,
        label_key=f"workspace.platform.{id}",
    )
    manifest.validate()
    return manifest


BUILTIN_PRESETS: list[ChannelManifest] = [
    _builtin(
        id="xiaohongshu",
        name="小红书",
        description="图文笔记：3:4 视觉卡片 + 标题/正文/话题标签。",
        content=ContentSpec(
            platform="xiaohongshu",
            title_max=20,
            body_max=1000,
            tags_max=10,
            supports_images=True,
        ),
        render=RenderSpec(renderer="paged_cards", width=1080, height=1440, theme="xhs-paper"),
        publish=PublishPlaybook(
            editor_url=XHS_EDITOR,
            steps=[
                PlaybookStep(
                    action="set_files",
                    selector='input[type="file"]',
                    timeout_ms=12_000,
                ),
                PlaybookStep(
                    action="inject_script",
                    script="builtin:xiaohongshu",
                    timeout_ms=15_000,
                ),
            ],
            success_selectors=['input[type="file"]'],
        ),
    ),
    _builtin(
        id="wechat",
        name="微信公众号",
        description="公众号图文：内联样式 HTML，可直接粘贴进编辑器。",
        content=ContentSpec(
            platform="wechat",
            title_max=64,
            body_max=5000,
            tags_max=0,
            supports_images=True,
            supports_html=True,
        ),
        render=RenderSpec(renderer="inline_html", width=677, height=0, theme="default"),
        publish=PublishPlaybook(
            editor_url=WECHAT_EDITOR,
            steps=[
                PlaybookStep(
                    action="inject_script",
                    script="builtin:wechat",
                    timeout_ms=15_000,
                ),
            ],
            success_selectors=[".ProseMirror", "#js_editor"],
        ),
    ),
    _builtin(
        id="zhihu",
        name="知乎",
        description="知乎回答/文章：富文本正文 + 标题。",
        content=ContentSpec(
            platform="zhihu",
            title_max=100,
            body_max=10_000,
            tags_max=5,
            supports_images=True,
            supports_html=True,
        ),
        render=RenderSpec(renderer="inline_html", theme="default"),
        publish=PublishPlaybook(
            editor_url=ZHIHU_EDITOR,
            steps=[
                PlaybookStep(
                    action="inject_script",
                    script="builtin:zhihu",
                    timeout_ms=15_000,
                ),
            ],
            success_selectors=[".public-DraftEditor-content", ".DraftEditor-root"],
        ),
    ),
    _builtin(
        id="shipinhao",
        name="视频号",
        description="短视频：分镜口播脚本，复制到视频号创作平台。",
        content=ContentSpec(
            platform="shipinhao",
            title_max=30,
            body_max=2000,
            tags_max=5,
            supports_images=False,
        ),
        render=RenderSpec(renderer="storyboard_script"),
        publish=PublishPlaybook(
            editor_url=SHIPINHAO_EDITOR,
            steps=[
                PlaybookStep(
                    action="clipboard",
                    value="{body}",
                    optional=True,
                ),
            ],
        ),
    ),
    _builtin(
        id="x_thread",
        name="X Thread",
        description="X / Twitter 推文串：按 280 字符切分为编号帖子。",
        content=ContentSpec(
            platform="x_thread",
            title_max=100,
            body_max=2000,
            tags_max=5,
            supports_images=True,
            lang="en",
        ),
        render=RenderSpec(renderer="structured_text", options={"postLimit": 280}),
        publish=PublishPlaybook(
            editor_url=X_EDITOR,
            steps=[
                PlaybookStep(
                    action="fill",
                    selector='[data-testid="tweetTextarea_0"]',
                    value="{body}",
                    optional=True,
                ),
            ],
            clipboard_fallback=True,
        ),
    ),
    _builtin(
        id="linkedin_carousel",
        name="LinkedIn Carousel",
        description="LinkedIn 轮播：4:5 视觉卡片，适配文档轮播上传。",
        content=ContentSpec(
            platform="linkedin_carousel",
            title_max=120,
            body_max=3000,
            tags_max=5,
            supports_images=True,
            lang="en",
        ),
        render=RenderSpec(renderer="paged_cards", width=1080, height=1350, theme="xhs-grid"),
        publish=PublishPlaybook(
            editor_url=LINKEDIN_EDITOR,
            steps=[
                PlaybookStep(
                    action="set_files",
                    selector='input[type="file"]',
                    optional=True,
                ),
                PlaybookStep(
                    action="fill",
                    selector='[contenteditable="true"]',
                    value="{body}",
                    optional=True,
                ),
            ],
        ),
    ),
    _builtin(
        id="newsletter_html",
        name="Newsletter",
        description="邮件通讯：内联 HTML，适用于 Substack / Ghost 等编辑器。",
        content=ContentSpec(
            platform="newsletter_html",
            title_max=120,
            body_max=20_000,
            tags_max=0,
            supports_images=True,
            supports_html=True,
            lang="en",
        ),
        render=RenderSpec(renderer="inline_html", theme="default"),
        publish=PublishPlaybook(
            editor_url=NEWSLETTER_EDITOR,
            steps=[
                PlaybookStep(
                    action="clipboard",
                    value="{html}",
                    optional=True,
                ),
            ],
        ),
    ),
]

ALIASES = {
    "xhs": "xiaohongshu",
    "redbook": "xiaohongshu",
    "wechat_html": "wechat",
    "wechat_mp": "wechat",
    "twitter": "x_thread",
    "x": "x_thread",
    "linkedin": "linkedin_carousel",
    "newsletter": "newsletter_html",
}

__all__ = ["ALIASES", "BUILTIN_PRESETS", "XHS_EDITOR"]
