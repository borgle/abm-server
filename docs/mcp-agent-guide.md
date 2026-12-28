# MCP 与 AI Agent 接入指南（v2.0 通用多渠道版）

## 1. 接入端点与认证方式

`abm-server` 原生实现了 **MCP Streamable HTTP** 协议，提供两个接入端点：

| 端点 | 适用场景 | 认证方式 |
|---|---|---|
| `POST /mcp` | Claude Desktop / Claude Code / Cursor 等支持 OAuth 2.1 的客户端 | **仅** OAuth 2.1 Bearer Access Token；元数据见 `/.well-known/oauth-authorization-server` 与 `/.well-known/oauth-protected-resource/mcp` |
| `POST /mcp/public` | 自注册脚本、未持有凭证的客户端 | 无需任何凭证，按来源 IP 限流 |

补充约定：

- `abm_*` API Key **不能**直接用于 `/mcp`。API Key 是给浏览器扩展与 REST 接口用的；MCP 侧通过 `api_key_list` / `api_key_create` / `api_key_revoke` 管理它们。
- `/mcp/public` 只暴露 1 个工具 `account_register`（注册申请），其余工具一律返回 `ABM_TOOL_NOT_FOUND`，限流为 15 分钟 10 次。
- 会话与租约：每次 `POST /mcp` 都重新校验 Bearer token 并写入请求上下文；`DELETE /mcp` 携带 `mcp-session-id` 时，`McpAuthMiddleware` 会调用 `gateway.release_session()` 释放该 MCP 会话占用的连接租约。
- OAuth 授权页不再选择浏览器；每次授权创建一个 MCP Agent，默认 `connection_mode=all`。绑定关系可在控制台「连接与 Key」中查看与调整，调整后下一个 `/mcp` 请求生效；错误 `ABM_CONNECTION_FORBIDDEN` 的 `action` 为 `open_account_portal`，提示去控制台调整 Agent 绑定。
- 浏览器工具要求目标账号至少有一个**在线扩展连接**；连接状态可用 `account_me` 查看。
- 面向人的接入页面：`GET /docs/mcp`。

---

## 2. 工具全景清单（46 个：41 个常规工具 + 5 个 `admin_*`）

`AUTHENTICATED_TOOLS` = 浏览器 24 + 创作 10 + 账号 7 = 41；管理员身份额外拼接 `ADMIN_TOOLS` 5 个，共 46。

### 2.1 浏览器连接与会话租约工具（4 个，服务端本机执行）
- `browser_open_session`：在指定浏览器连接上开启独占会话租约（`connectionId`, `ttlSeconds`, `groupTitle`, `collapsed`, `priority`），返回 `browserSessionId`。
- `browser_close_session`：释放 `browserSessionId` 租约。
- `browser_stage_video`：把 `base64` 或 `url` 视频投递至扩展内存暂存区（`delivery` 支持直连下载，不落服务器磁盘）。
- `browser_send_notice`：向当前凭证绑定的在线扩展推送通知（`title`, `level`, `body`, `actionUrl`）。

### 2.2 浏览器页面自动化工具（20 个，透传至 Chrome 扩展执行）

> 扩展侧注册表为 `abm-extension/src/tools/registry.js`，服务端定义在 `abm_server/tools/browser.py`，两侧工具名必须一一对应（扩展 `test/parity.mjs` 校验数量）。这 20 个工具都额外接受可选 `browserSessionId`：传了就走该租约指定的连接，不传则由服务端按凭证绑定的在线连接自动路由。

- **脚本与读取**：`browser_inject_script`（主环境执行 JS，CSP 拦截时回退 CDP）、`browser_read_page_data`（读 `window` 上点分路径）、`browser_extract_data`（`source`: element / window / document，`all` 取列表）
- **导航**：`browser_navigate`（`waitUntil`、按目标 URL 推导复用范围）、`browser_control`（`action`: `close_tab` / `get_tab` / `update_tab` / `query_tabs` / `activate_tab` / `close_group`）
- **DOM 交互**：`browser_click`（选择器或可见文本）、`browser_fill`（input/textarea/contenteditable）、`browser_keyboard`（按键序列）、`browser_wait_elements`
- **截图**：`browser_screenshot` — `mode`: `viewport`（默认）/ `fullPage`（`maxHeight` 可裁剪超长页）/ `element`（配合 `selector`）；`format`: `jpeg` / `png`；`quality` 默认 70；`maxWidth` 默认 1280（0 表示不缩放）；`downloadAs` 可额外落盘。结果以 MCP `ImageContent` 返回，base64 只出现在 image 块里。
- **文件注入**：`browser_upload_file`（单文件 base64）、`browser_set_files`（多文件 base64）、`browser_set_files_from_urls`（URL 下载后注入）、`browser_set_files_native`（本地绝对路径，大文件首选，字节不经服务端）、`browser_set_video_to_page`、`browser_download_video_from_url`
- **CDP 网络与真实输入**：`browser_network_intercept`（`cmd`: `start` / `stop` / `list` / `detail`）、`browser_mouse_click`、`browser_mouse_scroll`、`browser_input_sequence`（回放鼠标/键盘/文本事件序列）

### 2.3 通用多渠道创作工具（10 个 `creation_*`）

| 工具名 | 功能说明 | 关键参数 |
|---|---|---|
| `creation_list_channels` | 列出内置与自定义渠道及其内容、渲染、发布剧本规格 | 无 |
| `creation_save_channel` | 以声明式 manifest 创建/更新自定义渠道（内置渠道只读，可先复制） | `channel`, `overwrite` |
| `creation_delete_channel` | 删除自定义渠道（内置渠道不可删） | `channelId` |
| `creation_list_assets` | 按项目或状态过滤列出创作资产 | `projectId`, `status`, `limit` |
| `creation_save_asset` | 新建资产或为已有资产追加新的 Markdown 版本 | `assetId`, `title`, `contentMd`, `platform`, `projectId`, `tags` |
| `creation_repurpose` | 调用配置的模型把长文或已有资产改写为平台稿（小红书/公众号等） | `platform`, `contentMd` / `sourceAssetId`, `targetAssetId`, `projectId`, `title`, `instruction` |
| `creation_render_export` | 渲染平台版式：公众号内联 HTML 或 1080×1440 小红书卡片（零 AI 绘图成本） | `assetId`, `target`, `styleId`, `subtitle`, `brandLabel`, `includeCover`, `showPageNumber` |
| `creation_open_publish` | 创建辅助发布任务，在用户已登录的 Chrome 中打开编辑器并自动填标题/正文/标签/卡片 | `assetId`, `platform`, `renderCardsFirst`, `styleId` |
| `creation_get_brand_kit` | 读取当前账号的品牌套件 | 无 |
| `creation_update_brand_kit` | 更新品牌套件（供改写与渲染自动套用） | `brandLabel`, `accentColor`, `tonePrompt`, `xhsCtaFooter`, `wechatSignatureMd`, `extras` |

> `creation_render_export` 的 `styleId` 可用 `xhs-paper`（默认）/ `xhs-ink` / `xhs-grid`（hosted 版另有 Pro 卡片风格）；`target` 既可填渠道 ID，也可填渲染器名 `paged_cards` / `inline_html` / `structured_text` / `storyboard_script`。

### 2.4 账号与凭证工具（7 个）

| 工具名 | 功能说明 | 关键参数 |
|---|---|---|
| `account_register` | 提交注册申请（`/mcp/public` 上唯一可用工具，不泄露邮箱是否已存在） | `email`, `password`, `displayName`, `applicationNote` |
| `account_me` | 当前凭证对应的账号、套餐、有效 Key 数量与扩展连接状态 | 无 |
| `account_update_profile` | 修改显示名 | `displayName` |
| `account_change_password` | 修改密码（可选 `revokeAgents`，默认吊销其他 Agent，调用方 Agent 保留） | `currentPassword`, `newPassword`, `revokeAgents?` |
| `api_key_list` | 列出 API Key 元数据（不返回密钥本身） | 无 |
| `api_key_create` | 创建 API Key 并在本次响应中返回一次明文 | `name` |
| `api_key_revoke` | 吊销 API Key 并断开使用它的扩展连接 | `keyId` |

> 注：在 `ABM_EDITION=hosted` 且当前凭证属于管理员时，额外暴露 5 个运维工具：`admin_list_users`, `admin_update_user`, `admin_get_settings`, `admin_update_settings`, `admin_list_audit`。

---

## 3. 典型 AI Agent 多渠道自动化工作流

```text
1. 确认连接与渠道：
   account_me()
   -> 检查套餐与扩展连接状态；无连接时浏览器类工具会失败。
   creation_list_channels()
   -> 查看 7 个内置渠道：xiaohongshu（小红书）、wechat（微信公众号）、zhihu（知乎）、
      shipinhao（视频号）、x_thread（X Thread）、linkedin_carousel（LinkedIn Carousel）、
      newsletter_html（Newsletter）；自定义渠道用 creation_save_channel 注册。

2. 沉淀母稿并一键多渠道改写：
   creation_save_asset(platform="master", title="独立开发者的多渠道分发架构", contentMd="...", tags=["独立开发", "AI"])
   creation_repurpose(sourceAssetId="<master_id>", platform="xiaohongshu", targetAssetId="<xhs_id>")

3. 渲染视觉卡片与内联排版包（自动套用 BrandKit）：
   creation_render_export(assetId="<xhs_id>", target="xiaohongshu", styleId="xhs-paper")
   creation_render_export(assetId="<wechat_id>", target="wechat")

4. 唤起用户本地已登录浏览器自动上传图片与填表：
   creation_open_publish(assetId="<xhs_id>", platform="xiaohongshu", styleId="xhs-paper")
   -> 打开创作者后台、上传渲染卡片、填好标题正文，停在发布按钮前等待人工确认。

5. 需要观察页面效果时直接截图：
   browser_screenshot(mode="viewport")
   -> 模型直接看到渲染结果，不必再让用户手工截图回传。
```

---

## 4. 结果与错误约定

- 普通工具返回 `content` 文本块，业务数据是其中的 JSON 字符串。
- `browser_screenshot` 返回 `[{type: "image", mimeType, data}, {type: "text", text: 元信息}]`；服务端 `_normalize_extension_result()` 把 `image` 块转成 MCP `ImageContent`，`text` 块里的元信息包含 `width` / `height` / `scale` / `bytes` / `truncated`。
- 工具级错误是 `isError=true` 的文本块，内容为 `{"code", "message", "retryable", "action"}`；HTTP 级错误（如鉴权失败）额外带 `request_id`，由 `error_body()` 统一生成。
- 常见 code：`ABM_INVALID_TOKEN`（`/mcp` 缺少或过期的 OAuth token，响应带 `WWW-Authenticate`）、`ABM_VALIDATION_ERROR`、`ABM_TOOL_NOT_FOUND`、`ABM_RATE_LIMITED`（`retryable=true`）、`ABM_TOOL_EXECUTION_FAILED`（扩展执行失败，`message` 为扩展侧原因）、`ABM_BROWSER_SESSION_INVALID`（`browserSessionId` 过期或连接离线，`retryable=true`）、`ABM_CONNECTION_FORBIDDEN`（连接不在当前 OAuth 授权范围内）、`ABM_INTERNAL_ERROR`。
- 浏览器类工具失败最常见的原因是扩展离线或目标标签页不可访问（`chrome://`、`devtools://` 等内部页不支持注入与截图）。
