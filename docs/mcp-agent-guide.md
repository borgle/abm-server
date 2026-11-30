# MCP 与 AI Agent 接入指南（v2.0 通用多渠道版）

## 1. 接入端点与认证方式

`abm-server` 原生实现了 **MCP Streamable HTTP** 协议，提供两个接入端点：

| 端点 | 适用场景 | 认证方式 |
|---|---|---|
| `POST /mcp` | Claude Desktop / Claude Code / Cursor 等支持 OAuth 2.1 的客户端 | OAuth 2.1 Bearer Access Token（自动发现 `/.well-known/oauth-authorization-server`）或 `abm_*` API Key |
| `POST /mcp/public` | 自动化脚本、自研 Agent、直接携带 API Key 的客户端 | `Authorization: Bearer abm_<your_api_key>` 或 `X-API-Key: abm_<your_api_key>` |

---

## 2. 工具全景清单（共 39 个核心工具）

### 2.1 浏览器连接与会话租约工具（4 个）
- `browser_list_connections`：列出当前账号下在线的 Chrome 浏览器扩展连接。
- `browser_open_session`：在指定浏览器连接上开启独占会话租约（返回 `browserSessionId`）。
- `browser_close_session`：释放 `browserSessionId` 租约。
- `browser_stage_video`：通过 URL 直连或 `/video-bridge` 字节桥将视频投递至浏览器扩展内存暂存区。

### 2.2 浏览器页面自动化工具（19 个，透传至 Chrome 扩展执行）
- **标签页与导航**：`browser_list_tabs`, `browser_get_active_tab`, `browser_open_tab`, `browser_close_tab`, `browser_activate_tab`, `browser_navigate`, `browser_reload_tab`, `browser_go_back`, `browser_go_forward`
- **DOM 交互与读取**：`browser_click`, `browser_fill`, `browser_press_key`, `browser_scroll`, `browser_evaluate`, `browser_snapshot`, `browser_screenshot`
- **文件、Cookie 与 CDP**：`browser_upload_file`, `browser_get_cookies`, `browser_cdp_send`

### 2.3 通用多渠道创作、渲染与辅助发布工具（12 个 `creation_*`）

| 工具名 | 功能说明 | 关键参数 |
|---|---|---|
| `creation_list_channels` | 列出所有可用渠道（7 个内置预设 + 用户自定义渠道）及其渲染器与规格摘要 | 无 |
| `creation_get_channel` | 获取指定渠道的完整 `ChannelManifest`（含 `prompt_spec`、`render_spec`、`publish_playbook`） | `channelId` |
| `creation_upsert_channel` | 创建或更新自定义渠道（受套餐自定义渠道数量上限保护，强制校验 `http/https` `editor_url`） | `channelId`, `displayName`, `manifest` |
| `creation_delete_channel` | 删除自定义渠道 | `channelId` |
| `creation_import_channel` | 从 `.abm-channel.json` 载荷导入自定义渠道 | `package` |
| `creation_export_channel` | 导出指定渠道为标准化 `.abm-channel.json` 载荷 | `channelId` |
| `creation_get_brand_kit` | 获取当前用户的全局 `BrandKit` 品牌视觉配置 | 无 |
| `creation_update_brand_kit` | 更新品牌名、句柄、强调色（`accentColor`）、角标（`brandLabel`）、卡片尾页 CTA 与公众号签名档 | `displayName`, `handle`, `accentColor`, `brandLabel`, `xhsCtaFooter`, `wechatSignatureMd` |
| `creation_list_assets` | 查询母稿与各渠道衍生稿件列表 | `platform`（可选过滤 `master` 或任意 `channel_id`）, `limit` |
| `creation_save_asset` | 创建或更新母稿/渠道稿件，并自动记录历史版本 | `assetId`（可选）, `platform`, `title`, `body`, `tags` |
| `creation_repurpose` | 将母稿（`master`）按目标渠道的 `PromptSpec` 智能改写为衍生稿（支持单个 `targetPlatform` 或批量 `targetPlatforms` 数组） | `assetId`, `targetPlatform` / `targetPlatforms`, `instructions` |
| `creation_render_export` | 调用目标渠道绑定的渲染器（`paged_cards` / `inline_html` / `structured_text` / `storyboard`）渲染并打包导出产物 | `assetId`, `target`（渠道 ID 或渲染器名）, `styleId`, `brandLabel` |
| `creation_open_publish` | 抢占 `priority=100` 高优先级浏览器会话并执行目标渠道的声明式 `PublishPlaybook` 自动填表与上传图片 | `assetId`, `platform`（任意内置或自定义 `channel_id`）, `exportId`, `connectionId` |

### 2.4 账号自省工具（4 个 `account_*`）
- `account_whoami`：查看当前认证用户、有效套餐档位（`local` / `free` / `pro` / `max`）与会话上下文。
- `account_get_usage`：查看今日与本月工具调用、AI 生成、Token 及存储配额消耗。
- `account_list_connections`：查看在线浏览器连接详情。
- `account_list_audit_events`：查看当前账号最近的安全审计事件。

> 注：在 `ABM_EDITION=hosted` 且当前凭证属于管理员时，还会通过 `HostedEditionPlugin` 额外暴露 5 个 `admin_*` 运维工具（`admin_search_users`, `admin_get_user_detail`, `admin_set_user_status`, `admin_list_user_connections`, `admin_query_audit_logs`）。

---

## 3. 典型 AI Agent 多渠道自动化工作流

```text
1. 发现或扩展渠道：
   creation_list_channels()
   -> 查看内置的 xiaohongshu / wechat / zhihu / shipinhao / x_thread / linkedin / wordpress，或调用 creation_upsert_channel 注册自定义渠道（如 instagram_carousel）。

2. 沉淀母稿并一键多渠道改写：
   creation_save_asset(platform="master", title="独立开发者的多渠道分发架构", body="...", tags=["独立开发", "AI"])
   creation_repurpose(assetId="...", targetPlatforms=["xiaohongshu", "wechat", "x_thread"])

3. 渲染视觉卡片与内联排版包（自动套用 BrandKit）：
   creation_render_export(assetId="<xhs_asset_id>", target="xiaohongshu", styleId="xhs-editorial")
   creation_render_export(assetId="<wechat_asset_id>", target="wechat", styleId="wechat-magazine")

4. 唤起用户本地已登录浏览器自动上传图片与填表：
   creation_open_publish(assetId="<xhs_asset_id>", platform="xiaohongshu", exportId="<export_id>")
   -> 用户本地浏览器自动打开创作者后台、上传全部渲染卡片并填好标题正文，停在发布按钮前等待用户点击确认。
```
