from __future__ import annotations

from typing import Any

from mcp import types

from ..tools.browser import BROWSER_TOOLS

_STATUS_VALUES = ["pending", "active", "rejected", "disabled"]
_PLAN_VALUES = ["free", "pro", "max"]
_CREATION_PLATFORMS = ["master", "xiaohongshu", "wechat", "zhihu", "shipinhao"]
_PUBLISH_PLATFORMS = [
    "xiaohongshu",
    "wechat",
    "zhihu",
    "shipinhao",
    "x_thread",
    "linkedin_carousel",
    "newsletter_html",
]
_EXPORT_TARGETS = [
    "wechat_html",
    "xhs_cards",
    "paged_cards",
    "inline_html",
    "structured_text",
    "storyboard_script",
]


def _tool(
    name: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
) -> types.Tool:
    return types.Tool(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": properties or {},
            "required": required or [],
            "additionalProperties": False,
        },
    )


ACCOUNT_TOOLS: tuple[types.Tool, ...] = (
    _tool(
        "account_register",
        "Submit an ABM account registration request. This public tool requires no "
        "existing credentials and does not reveal whether the email already exists.",
        {
            "email": {"type": "string", "format": "email"},
            "password": {"type": "string", "minLength": 10},
            "displayName": {"type": "string", "minLength": 1, "maxLength": 120},
            "applicationNote": {"type": "string", "maxLength": 2000},
        },
        ["email", "password", "displayName"],
    ),
    _tool(
        "account_me",
        "Read the account, plan, active key count, and extension connection status "
        "for the current MCP credential.",
    ),
    _tool(
        "account_update_profile",
        "Update the display name of the current account.",
        {
            "displayName": {"type": "string", "minLength": 1, "maxLength": 120},
        },
        ["displayName"],
    ),
    _tool(
        "account_change_password",
        "Change the current account password. Other account sessions are revoked. "
        "revokeAgents controls whether other MCP agents are revoked (default true); "
        "the calling agent stays valid.",
        {
            "currentPassword": {"type": "string", "minLength": 1},
            "newPassword": {"type": "string", "minLength": 10},
            "revokeAgents": {"type": "boolean", "default": True},
        },
        ["currentPassword", "newPassword"],
    ),
    _tool(
        "api_key_list",
        "List API Key metadata for the current account without returning key secrets.",
    ),
    _tool(
        "api_key_create",
        "Create an API Key for the current account and return the secret once in this response.",
        {
            "name": {"type": "string", "minLength": 1, "maxLength": 120},
        },
        ["name"],
    ),
    _tool(
        "api_key_revoke",
        "Revoke an API Key for the current account and close extension connections using it.",
        {
            "keyId": {"type": "string", "minLength": 1},
        },
        ["keyId"],
    ),
)


ADMIN_TOOLS: tuple[types.Tool, ...] = (
    _tool(
        "admin_list_users",
        "List accounts as an administrator, optionally filtered by status and keyword. "
        "Requires an administrator account.",
        {
            "status": {"type": "string", "enum": _STATUS_VALUES},
            "q": {"type": "string", "maxLength": 120},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
        },
    ),
    _tool(
        "admin_update_user",
        "Update an account's status, plan, plan expiry, or note as an administrator. "
        "Requires an administrator account.",
        {
            "userId": {"type": "string", "minLength": 1},
            "status": {"type": "string", "enum": _STATUS_VALUES},
            "planCode": {"type": "string", "enum": _PLAN_VALUES},
            "planExpiresAt": {
                "type": ["string", "null"],
                "description": "ISO 8601 timestamp; pass null to clear the expiry.",
            },
            "reason": {"type": "string", "maxLength": 1000},
        },
        ["userId"],
    ),
    _tool(
        "admin_get_settings",
        "Read system settings as an administrator. Requires an administrator account.",
    ),
    _tool(
        "admin_update_settings",
        "Update the registration approval policy as an administrator. "
        "Requires an administrator account.",
        {
            "registrationRequireApproval": {"type": "boolean"},
        },
        ["registrationRequireApproval"],
    ),
    _tool(
        "admin_list_audit",
        "Read account audit events as an administrator. Requires an administrator account.",
        {
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
        },
    ),
)

CREATION_TOOLS: tuple[types.Tool, ...] = (
    _tool(
        "creation_list_assets",
        "List creation studio assets for the current account, "
        "optionally filtered by project or status.",
        {
            "projectId": {"type": "string", "description": "Optional project ID filter."},
            "status": {
                "type": "string",
                "enum": ["draft", "review", "approved", "published"],
                "description": "Optional asset status filter.",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        },
    ),
    _tool(
        "creation_save_asset",
        "Create a new creation studio asset or save a new Markdown version to an existing asset.",
        {
            "assetId": {
                "type": "string",
                "description": (
                    "Existing asset ID to append a version to. Omit to create a new asset."
                ),
            },
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "contentMd": {
                "type": "string",
                "description": "Markdown body content.",
            },
            "platform": {
                "type": "string",
                "enum": _CREATION_PLATFORMS,
                "default": "master",
            },
            "projectId": {"type": "string", "description": "Optional project ID."},
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional tags or hashtags.",
            },
        },
        ["title", "contentMd"],
    ),
    _tool(
        "creation_repurpose",
        "Repurpose a long-form Markdown draft or an existing asset into a platform-specific "
        "draft (such as Xiaohongshu note or WeChat article) using the configured model.",
        {
            "platform": {
                "type": "string",
                "enum": _CREATION_PLATFORMS,
                "default": "xiaohongshu",
                "description": "Target platform style.",
            },
            "contentMd": {
                "type": "string",
                "description": (
                    "Source Markdown text to repurpose. Required when sourceAssetId is omitted."
                ),
            },
            "sourceAssetId": {
                "type": "string",
                "description": "Existing asset ID to read source Markdown from.",
            },
            "targetAssetId": {
                "type": "string",
                "description": "Optional target asset ID to overwrite as a new version.",
            },
            "projectId": {"type": "string", "description": "Optional project ID."},
            "title": {"type": "string", "maxLength": 200, "description": "Optional title hint."},
            "instruction": {
                "type": "string",
                "maxLength": 400,
                "description": "Optional extra writing or tone instructions.",
            },
        },
        ["platform"],
    ),
    _tool(
        "creation_render_export",
        "Render an asset into a platform layout export: inline-styled WeChat HTML or "
        "1080x1440 Xiaohongshu visual cards (zero AI image cost).",
        {
            "assetId": {"type": "string", "minLength": 1},
            "target": {
                "type": "string",
                "enum": _EXPORT_TARGETS,
                "description": "Export format: wechat_html or xhs_cards.",
            },
            "styleId": {
                "type": "string",
                "default": "xhs-paper",
                "description": (
                    "Visual theme ID (e.g. xhs-paper, xhs-ink, xhs-grid, default, "
                    "or hosted Pro themes)."
                ),
            },
            "subtitle": {
                "type": "string",
                "maxLength": 120,
                "description": "Optional cover subtitle for Xiaohongshu cards.",
            },
            "brandLabel": {
                "type": "string",
                "maxLength": 32,
                "description": (
                    "Optional custom brand pill label (requires hosted Pro plan; "
                    "pass empty string to hide)."
                ),
            },
            "includeCover": {"type": "boolean", "default": True},
            "showPageNumber": {"type": "boolean", "default": True},
        },
        ["assetId", "target"],
    ),
    _tool(
        "creation_open_publish",
        "Create an assistive publishing task for an asset, open the platform editor in the "
        "user's connected Chrome, and auto-fill title, body, tags, and rendered cards without "
        "clicking the final publish button.",
        {
            "assetId": {"type": "string", "minLength": 1},
            "platform": {
                "type": "string",
                "enum": _PUBLISH_PLATFORMS,
                "description": "Target publishing platform.",
            },
            "renderCardsFirst": {
                "type": "boolean",
                "default": True,
                "description": (
                    "When publishing to xiaohongshu, automatically render visual cards "
                    "first if none exist."
                ),
            },
            "styleId": {
                "type": "string",
                "default": "xhs-paper",
                "description": "Card style ID to use when rendering cards automatically.",
            },
        },
        ["assetId", "platform"],
    ),
    _tool(
        "creation_list_channels",
        "List built-in and user-defined publishing channels with their content, "
        "render, and publishing playbook specs.",
    ),
    _tool(
        "creation_save_channel",
        "Create or update a user-defined publishing channel from a declarative manifest. "
        "Built-in channels are read-only and can be copied into a custom channel first.",
        {
            "channel": {
                "type": "object",
                "description": (
                    "Channel manifest with id, name, content, render and publish sections."
                ),
                "additionalProperties": True,
            },
            "overwrite": {"type": "boolean", "default": False},
        },
        ["channel"],
    ),
    _tool(
        "creation_delete_channel",
        "Delete a user-defined publishing channel. Built-in channels cannot be deleted.",
        {"channelId": {"type": "string", "minLength": 1}},
        ["channelId"],
    ),
    _tool(
        "creation_get_brand_kit",
        "Read the current account's brand kit (label, accent color, tone prompt, "
        "Xiaohongshu CTA footer and WeChat signature).",
    ),
    _tool(
        "creation_update_brand_kit",
        "Update the account brand kit used automatically by drafts and rendered exports.",
        {
            "brandLabel": {"type": "string", "maxLength": 32},
            "accentColor": {"type": "string", "maxLength": 7},
            "tonePrompt": {"type": "string", "maxLength": 600},
            "xhsCtaFooter": {"type": "string", "maxLength": 300},
            "wechatSignatureMd": {"type": "string", "maxLength": 1200},
            "extras": {"type": "object", "additionalProperties": True},
        },
    ),
)

PUBLIC_TOOLS: tuple[types.Tool, ...] = (ACCOUNT_TOOLS[0],)
AUTHENTICATED_TOOLS: tuple[types.Tool, ...] = BROWSER_TOOLS + CREATION_TOOLS + ACCOUNT_TOOLS
ALL_TOOLS: tuple[types.Tool, ...] = AUTHENTICATED_TOOLS + ADMIN_TOOLS

PUBLIC_TOOL_BY_NAME = {tool.name: tool for tool in PUBLIC_TOOLS}
CREATION_TOOL_BY_NAME = {tool.name: tool for tool in CREATION_TOOLS}
AUTHENTICATED_TOOL_BY_NAME = {tool.name: tool for tool in AUTHENTICATED_TOOLS}
ADMIN_TOOL_BY_NAME = {tool.name: tool for tool in ADMIN_TOOLS}
TOOL_BY_NAME = {tool.name: tool for tool in ALL_TOOLS}

# Compatibility aliases for existing callers and tests.
TOOLS = AUTHENTICATED_TOOLS
