"""Browser-assisted publishing tasks.

Publishing is intentionally assistive: ABM opens the platform editor in a
high-priority, foreground tab group, keeps the content snapshot for copying,
and never clicks the final publish button.
"""

from __future__ import annotations

import base64
import contextlib
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ApiError
from ..extension_gateway import GatewayCallError
from ..models import (
    CreationAsset,
    CreationAssetVersion,
    CreationMedia,
    CreationPublication,
    User,
    utcnow,
)
from ..storage import ObjectStorage, StorageError
from .layout import parse_blocks, render_wechat
from .service import get_asset

# ``label`` stays as the Chinese fallback; ``labelKey`` lets the web UI render
# the name in the active language (workspace.platform.* in workspace-i18n.js).
PUBLISH_TARGETS: dict[str, dict[str, Any]] = {
    "xiaohongshu": {
        "label": "小红书",
        "labelKey": "workspace.platform.xiaohongshu",
        "editorUrl": "https://creator.xiaohongshu.com/publish/publish?target=image",
    },
    "wechat": {
        "label": "公众号",
        "labelKey": "workspace.platform.wechat",
        "editorUrl": "https://mp.weixin.qq.com/",
    },
    "zhihu": {
        "label": "知乎",
        "labelKey": "workspace.platform.zhihu",
        "editorUrl": "https://zhuanlan.zhihu.com/write",
    },
    "shipinhao": {
        "label": "视频号",
        "labelKey": "workspace.platform.shipinhao",
        "editorUrl": "https://channels.weixin.qq.com/platform/post/create",
    },
    "x_thread": {
        "label": "X Thread",
        "labelKey": "workspace.platform.x_thread",
        "editorUrl": "https://x.com/compose/post",
    },
    "linkedin_carousel": {
        "label": "LinkedIn",
        "labelKey": "workspace.platform.linkedin_carousel",
        "editorUrl": "https://www.linkedin.com/feed/?shareActive=true",
    },
    "newsletter_html": {
        "label": "Newsletter",
        "labelKey": "workspace.platform.newsletter_html",
        "editorUrl": "https://www.substack.com/publish/post",
    },
}

_XHS_AUTOFILL_SCRIPT = """
const { title, body, tags } = args || {};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const tabs = Array.from(document.querySelectorAll('.creator-tab, [role="tab"], span, div'));
const imageTab = tabs.find(
  (el) => el.textContent && el.textContent.trim() === '上传图文' && el.children.length === 0
);
if (imageTab) {
  imageTab.click();
  await sleep(300);
}

const tagLine = tags && tags.length
  ? tags.map((t) => (String(t).startsWith('#') ? t : `#${t}`)).join(' ')
  : '';
const fullBody = tagLine ? `${body || ''}\\n\\n${tagLine}`.trim() : (body || '');

const setNativeValue = (el, val) => {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set
    || Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
  if (setter) setter.call(el, val);
  else el.value = val;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
};

let filledTitle = false;
let filledBody = false;

for (let attempt = 0; attempt < 12; attempt++) {
  const titleInput = document.querySelector(
    'input[placeholder*="标题"], input.d-text, .titleInput input, [class*="title"] input'
  );
  if (titleInput && title && !filledTitle) {
    titleInput.focus();
    setNativeValue(titleInput, String(title).slice(0, 20));
    filledTitle = true;
  }

  const editorSelector = [
    '#post-textarea',
    '.ql-editor',
    '.tiptap.ProseMirror',
    '[contenteditable="true"][role="textbox"]',
    '[contenteditable="true"]',
  ].join(', ');
  const editor = document.querySelector(editorSelector);
  if (editor && fullBody && !filledBody) {
    editor.focus();
    editor.innerHTML = '';
    const lines = fullBody.split(/\\r?\\n/);
    for (const line of lines) {
      const p = document.createElement('p');
      p.textContent = line || '\\u200b';
      editor.appendChild(p);
    }
    editor.dispatchEvent(new Event('input', { bubbles: true }));
    filledBody = true;
  }

  if (filledTitle && filledBody) break;
  await sleep(400);
}

return { filledTitle, filledBody };
"""

_WECHAT_AUTOFILL_SCRIPT = """
const { title, html, body } = args || {};
const setNativeValue = (el, val) => {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set
    || Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
  if (setter) setter.call(el, val);
  else el.value = val;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
};

let filledTitle = false;
let filledBody = false;

const titleInput = document.querySelector(
  '#title, input[placeholder*="标题"], textarea[placeholder*="标题"]'
);
if (titleInput && title) {
  titleInput.focus();
  setNativeValue(titleInput, String(title).slice(0, 64));
  filledTitle = true;
}

const prose = document.querySelector(
  '.ProseMirror, #ueditor_0, .edui-body-container, [contenteditable="true"]'
);
if (prose && (html || body)) {
  if (prose.tagName === 'IFRAME' && prose.contentDocument?.body) {
    prose.contentDocument.body.innerHTML = html || body;
    filledBody = true;
  } else {
    prose.focus();
    prose.innerHTML = html || body;
    prose.dispatchEvent(new Event('input', { bubbles: true }));
    filledBody = true;
  }
}

window.__ABM_DRAFT_SNAPSHOT__ = { title, html, body };
return { filledTitle, filledBody };
"""

_ZHIHU_AUTOFILL_SCRIPT = """
const { title, body } = args || {};
let filledTitle = false;
let filledBody = false;

const titleInput = document.querySelector(
  'textarea[placeholder*="标题"], input[placeholder*="标题"], .WriteIndex-titleInput input'
);
if (titleInput && title) {
  titleInput.focus();
  titleInput.value = String(title).slice(0, 100);
  titleInput.dispatchEvent(new Event('input', { bubbles: true }));
  filledTitle = true;
}

const editor = document.querySelector('.public-DraftEditor-content, [contenteditable="true"]');
if (editor && body) {
  editor.focus();
  document.execCommand('selectAll', false);
  document.execCommand('insertText', false, body);
  filledBody = true;
}

return { filledTitle, filledBody };
"""


def publication_dict(item: CreationPublication, *, include_body: bool = False) -> dict[str, Any]:
    payload = {
        "id": item.id,
        "assetId": item.asset_id,
        "platform": item.platform,
        "platformLabel": PUBLISH_TARGETS.get(item.platform, {}).get("label", item.platform),
        "status": item.status,
        "title": item.title,
        "targetUrl": item.target_url,
        "publishedUrl": item.published_url,
        "errorCode": item.error_code,
        "errorMessage": item.error_message,
        "createdAt": item.created_at.isoformat(),
        "updatedAt": item.updated_at.isoformat(),
        "openedAt": item.opened_at.isoformat() if item.opened_at else None,
        "closedAt": item.closed_at.isoformat() if item.closed_at else None,
        "hasSession": bool(item.browser_session_id),
    }
    if include_body:
        payload["body"] = item.body
    return payload


async def create_publication(
    session: AsyncSession,
    user: User,
    *,
    asset_id: str,
    platform: str,
) -> CreationPublication:
    target = PUBLISH_TARGETS.get(platform)
    if target is None:
        raise ApiError(422, "ABM_VALIDATION_ERROR", "Unknown publishing platform.")
    asset = await get_asset(session, user.id, asset_id)
    version = (
        await session.get(CreationAssetVersion, asset.current_version_id)
        if asset.current_version_id
        else None
    )
    publication = CreationPublication(
        user_id=user.id,
        asset_id=asset.id,
        platform=platform,
        status="queued",
        title=asset.title,
        body=version.content_md if version else "",
        target_url=target["editorUrl"],
    )
    session.add(publication)
    await session.flush()
    return publication


async def list_publications(
    session: AsyncSession,
    user_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[CreationPublication]:
    query = (
        select(CreationPublication)
        .where(CreationPublication.user_id == user_id)
        .order_by(CreationPublication.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list((await session.scalars(query)).all())


async def count_publications(session: AsyncSession, user_id: str) -> int:
    return int(
        await session.scalar(
            select(func.count(CreationPublication.id)).where(CreationPublication.user_id == user_id)
        )
        or 0
    )


async def get_publication(
    session: AsyncSession, user_id: str, publication_id: str
) -> CreationPublication:
    item = await session.get(CreationPublication, publication_id)
    if item is None or item.user_id != user_id:
        raise ApiError(404, "ABM_NOT_FOUND", "Publishing task not found.")
    return item


async def _load_autofill_payload(
    session: AsyncSession,
    storage: ObjectStorage | None,
    user_id: str,
    publication: CreationPublication,
) -> tuple[list[str], list[dict[str, str]], str]:
    tags: list[str] = []
    files: list[dict[str, str]] = []
    wechat_html = ""

    if publication.asset_id:
        asset = await session.get(CreationAsset, publication.asset_id)
        if asset is not None and asset.user_id == user_id:
            tags = [str(item) for item in (asset.tags or []) if item][:10]

    if publication.platform in {"wechat", "newsletter_html"}:
        blocks = parse_blocks(publication.body or "")
        if blocks:
            wechat_html, _ = render_wechat(publication.title, blocks)

    if publication.platform == "xiaohongshu" and storage is not None and publication.asset_id:
        media_rows = list(
            await session.scalars(
                select(CreationMedia)
                .where(
                    CreationMedia.user_id == user_id,
                    CreationMedia.asset_id == publication.asset_id,
                    CreationMedia.status == "ready",
                    CreationMedia.trashed_at.is_(None),
                )
                .order_by(CreationMedia.created_at.asc())
            )
        )
        cards = [row for row in media_rows if row.kind == "card"]
        chosen = cards if cards else [row for row in media_rows if row.role == "cover"]
        chosen.sort(key=lambda row: int((row.meta or {}).get("page") or 0))
        for idx, row in enumerate(chosen[:9], start=1):
            if not row.storage_key:
                continue
            with contextlib.suppress(StorageError, OSError):
                raw = await storage.get(row.storage_key)
                ext = "png" if row.mime == "image/png" else "jpg"
                files.append(
                    {
                        "fileName": f"card-{idx:02d}.{ext}",
                        "mimeType": row.mime or "image/png",
                        "base64Data": base64.b64encode(raw).decode("ascii"),
                    }
                )
    return tags, files, wechat_html


async def _autofill_editor(
    gateway: Any,
    *,
    connection_id: str,
    context: dict[str, Any],
    platform: str,
    title: str,
    body: str,
    tags: list[str],
    files: list[dict[str, str]],
    wechat_html: str,
) -> None:
    if platform == "xiaohongshu":
        if files:
            with contextlib.suppress(GatewayCallError):
                await gateway.call_tool(
                    connection_id=connection_id,
                    name="browser_set_files",
                    arguments={
                        "selector": 'input[type="file"]',
                        "files": files,
                        "timeout": 12_000,
                    },
                    context=context,
                )
        with contextlib.suppress(GatewayCallError):
            await gateway.call_tool(
                connection_id=connection_id,
                name="browser_inject_script",
                arguments={
                    "code": _XHS_AUTOFILL_SCRIPT,
                    "args": {"title": title, "body": body, "tags": tags},
                },
                context=context,
            )
    elif platform == "wechat":
        with contextlib.suppress(GatewayCallError):
            await gateway.call_tool(
                connection_id=connection_id,
                name="browser_inject_script",
                arguments={
                    "code": _WECHAT_AUTOFILL_SCRIPT,
                    "args": {"title": title, "html": wechat_html, "body": body},
                },
                context=context,
            )
    elif platform == "zhihu":
        with contextlib.suppress(GatewayCallError):
            await gateway.call_tool(
                connection_id=connection_id,
                name="browser_inject_script",
                arguments={
                    "code": _ZHIHU_AUTOFILL_SCRIPT,
                    "args": {"title": title, "body": body},
                },
                context=context,
            )


async def open_publication(
    session: AsyncSession,
    gateway: Any,
    user: User,
    publication: CreationPublication,
    *,
    storage: ObjectStorage | None = None,
) -> CreationPublication:
    if publication.status in {"ready", "published", "closed"}:
        return publication
    target = PUBLISH_TARGETS.get(publication.platform)
    if target is None:
        raise ApiError(422, "ABM_VALIDATION_ERROR", "Unknown publishing platform.")

    tags, files, wechat_html = await _load_autofill_payload(session, storage, user.id, publication)
    from .playbook import PlaybookRunner, load_playbook_overrides

    playbook_overrides = await load_playbook_overrides(session)

    browser_session_id = f"pub_{uuid4().hex}"
    group_title = f"ABM · 发布 · {target['label']}"
    publication.status = "opening"
    publication.error_code = None
    publication.error_message = None
    publication.updated_at = utcnow()
    await session.flush()
    # Release the write lock before the browser call: it can take up to the
    # navigation timeout, and holding SQLite's writer lock that long makes every
    # other request fail with "database is locked".
    await session.commit()

    try:
        connection_id = await gateway.acquire_connection_for_session(
            user_id=user.id,
            session_id=browser_session_id,
            priority=100,
            group_title=group_title,
            collapsed=False,
            ttl_seconds=60 * 60,
        )
        context = gateway.session_context(user.id, browser_session_id) or {
            "taskId": browser_session_id,
            "groupTitle": group_title,
            "collapsed": False,
        }
        from .channels import get_registry

        manifest = get_registry().get(publication.platform)
        if manifest is None:
            raise GatewayCallError(
                "ABM_CHANNEL_UNKNOWN",
                "Unknown publishing channel.",
                retryable=False,
            )
        run = await PlaybookRunner(gateway).run(
            manifest,
            connection_id=connection_id,
            context=context,
            payload={
                "title": publication.title,
                "body": publication.body,
                "html": wechat_html,
                "tags": " ".join(f"#{tag}" for tag in tags),
                "files": files,
                "url": target["editorUrl"],
            },
            overrides=playbook_overrides,
        )
        if not run.ok:
            await gateway.release_session(user.id, browser_session_id)
            publication.status = "needs_attention"
            publication.error_code = run.error_code or "ABM_PLAYBOOK_FAILED"
            publication.error_message = run.error_message or "Publishing playbook failed."
            publication.updated_at = utcnow()
            await session.flush()
            return publication
    except GatewayCallError as exc:
        await gateway.release_session(user.id, browser_session_id)
        publication.status = (
            "needs_attention"
            if exc.retryable and exc.action in {"open_extension", "wait", "reauthenticate"}
            else "failed"
        )
        publication.error_code = exc.code
        publication.error_message = exc.message
        publication.updated_at = utcnow()
        await session.flush()
        return publication

    publication.status = "ready"
    publication.browser_session_id = browser_session_id
    publication.connection_id = connection_id
    publication.target_url = target["editorUrl"]
    publication.opened_at = utcnow()
    publication.updated_at = utcnow()
    await session.flush()
    return publication


async def close_publication(
    session: AsyncSession,
    gateway: Any,
    user: User,
    publication: CreationPublication,
    *,
    status: str = "closed",
) -> CreationPublication:
    browser_session_id = publication.browser_session_id
    if browser_session_id:
        context = gateway.session_context(user.id, browser_session_id)
        if context is not None:
            with contextlib.suppress(GatewayCallError):
                await gateway.call_tool(
                    connection_id=context["connectionId"],
                    name="browser_control",
                    arguments={"action": "close_group", "params": {}},
                    context=context,
                )
        await gateway.release_session(user.id, browser_session_id)
    publication.browser_session_id = None
    publication.connection_id = None
    publication.status = status
    publication.closed_at = utcnow()
    publication.updated_at = utcnow()
    await session.flush()
    return publication


async def mark_published(
    session: AsyncSession,
    gateway: Any,
    user: User,
    publication: CreationPublication,
    *,
    published_url: str | None,
) -> CreationPublication:
    publication.published_url = published_url
    return await close_publication(session, gateway, user, publication, status="published")


__all__ = [
    "PUBLISH_TARGETS",
    "close_publication",
    "count_publications",
    "create_publication",
    "get_publication",
    "list_publications",
    "mark_published",
    "open_publication",
    "publication_dict",
]
