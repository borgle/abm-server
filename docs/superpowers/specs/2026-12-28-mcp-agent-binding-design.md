# MCP Agent 与浏览器绑定管理设计

日期：2026-12-28
范围：`abm-server`（core），同步更新 `abm-cloud` 中依赖该流程的测试
状态：待评审

## 1. 背景

当前 MCP OAuth 授权页要求用户在授权时当场选择「固定一个浏览器」或「指定多个浏览器」，绑定策略写在授权码与 access/refresh token 的 `connection_mode` / `connection_ids` 字段上，随 refresh 轮换沿用。问题：

- 授权时选择浏览器使用不便，且控制台没有任何地方能看到「哪个 MCP 客户端（Agent）能操作哪些浏览器」。
- 调整绑定只能重新走一遍 OAuth 授权，或直接改数据库。
- 现有 `pinned` 模式在可管理绑定场景下没有独立语义，只是单元素集合的特例。

## 2. 目标与非目标

目标：

- 授权只确认账号身份与权限范围；浏览器绑定默认「全部可用」，不再在授权页选择。
- 「Agent ↔ 浏览器」成为独立的、可查看、可修改、可吊销的绑定关系，改绑立即生效、无需重新授权。
- 控制台「连接与 Key」页提供 Agent 列表、改名、编辑绑定、吊销、删除。
- 建立清晰的过期与清理机制（重新授权替换、自然过期、定期回收）。
- 未正式发布，不做向后兼容：清理旧字段、旧数据、旧文案。

非目标：

- 不改变浏览器工具集合与扩展协议 `abm/1`。
- 不改变 API Key 语义（API Key 仍对应扩展连接，一个 Key 可连接多个浏览器）。
- 不新增 MCP 工具用于管理绑定（管理入口仅在控制台）。

## 3. 核心概念与已确认决策

- **Agent**：一次 OAuth 授权，对应一条 `mcp_agents` 记录。可在控制台手动改名以区分多个 Agent。
- **浏览器绑定粒度**：API Key（`ApiKey.id`），沿用 `connection_ids` 语义。
- **绑定模式**：仅 `all`（全部在线浏览器可用，`connection_ids` 为空）与 `selected`（仅指定 API Key 可用；允许空列表，表示当前无可用浏览器）。删除 `pinned` 概念。
- **授权页**：不选择浏览器，新 Agent 默认 `all`。
- **实时生效**：策略不在 token 中固化；每次 `/mcp` 请求从 Agent 记录读取当前绑定。
- **重新认证**：同一 `(user_id, client_id)` 的新授权替换旧活跃 Agent（自动吊销旧 Agent 及其 token）。
- **管理入口**：现有 `/console/connections` 页。
- **改密选项**：用户自己修改密码时可选是否同步吊销名下 Agent。

## 4. 数据模型

### 4.1 新表 `mcp_agents`（模型 `McpAgent`）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `String(36)` PK | `new_id()` |
| `user_id` | `String(36)` FK `users.id` ON DELETE CASCADE, NOT NULL | 所属账号 |
| `client_id` | `String(64)` NOT NULL | 对应 `oauth_clients.client_id` |
| `name` | `String(120)` NOT NULL | 可编辑名称；默认取 client 的 `client_name`，缺失时 `MCP Agent` |
| `connection_mode` | `String(16)` NOT NULL DEFAULT `'all'` | `all` / `selected` |
| `connection_ids` | `JSON` NOT NULL DEFAULT `[]` | 绑定的 API Key id 列表；`all` 时必须为空 |
| `created_at` | `DateTime(timezone=True)` NOT NULL | |
| `updated_at` | `DateTime(timezone=True)` NOT NULL | |
| `last_used_at` | `DateTime(timezone=True)` NULL | `/mcp` 鉴权成功时更新，节流：距上次更新不足 60 秒不写 |
| `revoked_at` | `DateTime(timezone=True)` NULL | |
| `revoked_reason` | `String(32)` NULL | `user`（控制台吊销）/ `reauthorized`（同 client 重新授权替换）/ `password`（自助改密勾选吊销）/ `account`（重置密码、账号级失效） |

索引：`ix_mcp_agents_user_revoked (user_id, revoked_at)`、`ix_mcp_agents_user_client (user_id, client_id)`。

Agent 状态为派生值，不落库：

- `revoked`：`revoked_at IS NOT NULL`
- `expired`：未吊销，但没有任何「未吊销且未过期」的 refresh token
- `active`：其余

### 4.2 OAuth 令牌与授权码表

- `oauth_authorization_codes`、`oauth_access_tokens`、`oauth_refresh_tokens`：
  - 删除 `connection_mode`、`connection_ids`。
  - 新增 `agent_id` `String(36)` NOT NULL，FK `mcp_agents.id` ON DELETE CASCADE，建索引。
- `oauth_pending_authorizations`、`oauth_clients` 结构不变。

### 4.3 迁移

新增迁移 `20261228_0020`（`down_revision = "20261130_0019"`）：

1. 删除 `oauth_authorization_codes`、`oauth_access_tokens`、`oauth_refresh_tokens` 的全部存量行（未发布，不回填）。
2. 创建 `mcp_agents` 表及索引。
3. 对三张表删除 `connection_mode` / `connection_ids`，新增 `agent_id` 与 FK/索引。

要求同时兼容 SQLite（`batch_alter_table`）与 PostgreSQL；`downgrade` 可反向重建旧列（不恢复数据）。

## 5. 授权与令牌流转

### 5.1 授权页与批准

- `oauth_consent.html` / `oauth-consent.js`：移除 `connectionMode` 单选、`pinned-connection` 下拉、`pool-connections` 复选列表及相关校验逻辑。只保留只读提示「可操作的浏览器：全部（授权后可在控制台调整）」。
- `POST /oauth/authorize`：不再读取/校验 `connectionMode`、`connectionIds`；`OAuthService.approve_authorization` 移除这两个参数。
- `approve_authorization`：
  - 创建一条 `McpAgent`：`client_id` 取待授权请求，`name` 取 `OAuthClient.client_name` 或 `MCP Agent`，`connection_mode="all"`，`connection_ids=[]`。
  - 将 `agent.id` 写入 `OAuthAuthorizationCode.agent_id`。
  - 审计事件 `ABM_OAUTH_AUTHORIZED` metadata：`clientId`、`agentId`、`scopes`。

### 5.2 授权码兑换（`exchange_authorization_code`）

同一事务内：

1. 校验授权码、吊销同 `(user_id, client_id)` 下其他 `revoked_at IS NULL` 的 Agent：置 `revoked_at = now`、`revoked_reason = "reauthorized"`，并吊销其全部 access/refresh token。
2. 为当前授权码关联的 Agent 签发 access/refresh token，写入 `agent_id`。
3. 若授权码从未兑换，该 Agent 无 token，由清理任务回收（见第 9 节）。

并发说明：对同一用户创建/替换 Agent 的写操作需串行化（复用 `McpService.key_locks` 或事务内锁），避免并发兑换产生两个活跃同 client Agent。

### 5.3 refresh 轮换

- `load_refresh_token`：token 未吊销、未过期，且其 Agent 未吊销。
- `exchange_refresh_token`：吊销旧 refresh，使用同一 `agent_id` 签发新 access/refresh；不触发同 client 替换。

### 5.4 access token 校验与运行时策略

- `load_access_token`：
  - token 有效 → 读取其 `agent_id` 对应的 Agent；Agent 不存在或已吊销 → 返回 `None`（客户端收到 401 后走重新授权）。
  - claims 写入：`user_id`、`token_id`、`agent_id`、`connection_mode`、`connection_ids`（取自 Agent **当前值**）。
  - 更新 Agent `last_used_at`（60 秒节流）。
- `RuntimeAuth` 增加 `agent_id: str | None`。
- `McpService._connection_policy(auth)` 简化为返回 `set[str] | None`（允许的 API Key id 集合，`None` 表示不限制）：
  - API Key 凭证 → `None`。
  - OAuth Agent：`connection_mode == "all"` → `None`；`connection_mode == "selected"` → `set(connection_ids)`（空集合表示无可用 Key）。
  - 删除 `pinned` 分支与 `preferred_api_key_id` 相关特判，调用方只按允许集合过滤/校验。
- 浏览器工具调用（`_call_browser_tool` / `_open_browser_session` / `_gateway_connection_id`）均按实时策略校验：
  - 显式 `browserSessionId` 所属 Key 不在允许集合 → `ABM_CONNECTION_FORBIDDEN`。
  - 不传 `browserSessionId` 时，OAuth 请求若无 MCP 传输会话 id → 继续要求先 `browser_open_session`（`ABM_BROWSER_SESSION_REQUIRED`）；有会话 id 时由 `acquire_connection_for_session` 按实时允许集合选取/续租。
- 错误语义调整：`ABM_CONNECTION_FORBIDDEN` 的 `action` 改为 `open_account_portal`，消息说明去控制台调整 Agent 绑定，不再提示重新授权。

### 5.5 实时改绑行为

- 生效时机：控制台保存后**下一个 MCP 请求**生效；正在执行的工具调用按进入时策略跑完。
- 收窄：
  - 显式 `browserSessionId` 会话：下一次调用返回 `ABM_CONNECTION_FORBIDDEN`；已打开标签页/任务组不主动关闭，租约到期或 `browser_close_session` 后释放；Agent 重新 `browser_open_session` 按新绑定选浏览器。
  - 默认路由（MCP 传输会话租约）：下一次调用丢弃不再允许的旧租约，从允许的在线 Key 中重选；无可用连接返回 `ABM_EXTENSION_OFFLINE` / `ABM_CONNECTION_BUSY`。
- 放宽：已有租约保持粘性不强制切换；新开的 `browser_open_session`、新 MCP 会话或旧租约过期后的调用使用新集合。
- 吊销 Agent：其 token 立即失效（下一请求 401）；租约按 TTL 自然过期。
- 吊销 API Key：现有断开扩展与释放租约逻辑不变；同时把该 Key 从所有 Agent 的 `connection_ids` 移除（`selected` 列表可能变空，合法）。

## 6. 控制台 API

新增 `abm_server/api/routes/mcp_agents.py`，前缀 `/api/v1/mcp-agents`：

- `GET /`：返回当前用户 Agent 列表（按 `created_at` 倒序，包含未清理的 revoked/expired 记录）。每项：
  - `id`、`name`、`clientId`、`clientName`、`connectionMode`、`connectionIds`
  - `connectionKeys`: `[{id, name, prefix, status}]`（按 key 表解析，找不到的 id 省略）
  - `status`: `active` / `revoked` / `expired`
  - `createdAt`、`updatedAt`、`lastUsedAt`、`revokedAt`、`revokedReason`
- `PATCH /{agent_id}`（`require_csrf`）：
  - body 可含 `name`、`connectionMode`、`connectionIds`。
  - 仅允许操作本人 Agent，否则 404。
  - 仅 `active` 状态 Agent 可编辑；`revoked` / `expired` 返回 409。
  - 校验：`name` 去除首尾空白后非空且 ≤120；`connectionMode` ∈ {`all`, `selected`}；`all` 时 `connectionIds` 必须为空；`selected` 时每个 id 必须是当前用户未吊销的 `ApiKey`，去重保序；允许空数组。
  - 更新 `updated_at`；审计 `ABM_MCP_AGENT_UPDATED`（metadata：`agentId`、变更字段）。
- `POST /{agent_id}/revoke`（`require_csrf`）：
  - 置 `revoked_at`、`revoked_reason="user"`；吊销其全部 access/refresh token；审计 `ABM_MCP_AGENT_REVOKED`。幂等（已吊销直接返回）。
- `DELETE /{agent_id}`（`require_csrf`）：
  - 仅允许删除 `revoked` 或 `expired` 的 Agent；活跃则返回 409。删除 Agent 级联删除其 token/code；审计 `ABM_MCP_AGENT_DELETED`。
- API Key 吊销接口（`DELETE /api/v1/api-keys/{key_id}`）在同一事务内从该用户所有 Agent 的 `connection_ids` 中移除该 key id。

领域逻辑放 `abm_server/mcp/agents.py`（列表/更新/吊销/删除/校验/状态派生），路由层只做 HTTP 转换。

## 7. 控制台 UI（`/console/connections`）

- 在 API Key 表下方新增「MCP Agents」卡片：
  - 表格列：名称、客户端（`clientName`）、可操作的浏览器、最近使用、状态、操作。
  - 绑定展示：`all` 显示「全部 Key」；`selected` 列出 Key 名称 + 前缀，已吊销 Key 标灰；空列表显示「无可用浏览器」。
  - 状态标签：活跃 / 已吊销 / 已过期。
  - 操作：活跃行有「编辑」「吊销」；失效行有「删除」。
  - 空状态提示「在 MCP 客户端完成 OAuth 授权后会出现在这里」。
- 编辑弹窗：
  - 名称输入框。
  - 单选「全部浏览器」/「指定 API Key」；选后者时展示当前用户未吊销 API Key 的多选列表（带在线/离线提示）。
  - 保存调用 `PATCH`，成功刷新列表；保存后提示改绑立即生效。
- 吊销需确认；删除需确认。
- 中文/英文 i18n 文案加入 `workspace-i18n.js`，模板通过 `data-i18n` 引用；遵循 `tests/test_workspace_template_i18n.py` 的键检查。

## 8. 密码修改与 Agent 吊销

### 8.1 控制台自助修改密码

- `PATCH /api/v1/auth/password` 请求体新增 `revoke_agents: bool = true`。
- 表单新增复选框「同时吊销所有 MCP Agent（需要重新授权）」，默认勾选。
- `revoke_agents=true`：吊销该用户全部活跃 Agent（`revoked_reason="password"`）及其全部 token。
- `revoke_agents=false`：Agent 与 token 保持不变。
- 无论选项如何，仍按现有逻辑吊销其他登录会话（保留当前会话）。
- 审计 `ABM_PASSWORD_CHANGED` metadata 增加 `revokeAgents`。

### 8.2 MCP 工具 `account_change_password`

- 新增可选参数 `revokeAgents: boolean`，默认 `true`。
- `true`：吊销该用户下**除调用方所在 Agent 外**的其他活跃 Agent（`revoked_reason="password"`）及其 token；调用方 Agent 及其 access/refresh token 保持有效。
- `false`：不吊销任何 Agent 与 token。
- 审计 `ABM_ACCOUNT_PASSWORD_CHANGED` metadata 增加 `revokeAgents`。
- 现有会话吊销行为保持不变；工具描述与 `mcp-agent-guide.md` 同步更新。

### 8.3 无选项路径

- 邮件重置密码（`password-reset/confirm`）：无条件吊销该用户全部 Agent 及其 token。
- 删除账号：随用户级联删除 Agent 与 token。
- 其他调用 `revoke_user_tokens` 的账号级失效路径：同步吊销 Agent（`revoked_reason="account"`）。

## 9. 清理机制

- **同 client 替换**：见 5.2。
- **自然过期**：列表状态按 refresh token 是否可用派生 `expired`。
- **定期清理**：新增 `abm_server/mcp/maintenance.py`，提供幂等函数 `cleanup_oauth_data(database, settings, now=None)`；在 `main.py` 启动每日后台循环（与 `_session_cleanup_loop` 同模式）：
  1. 删除过期 `oauth_pending_authorizations`。
  2. 删除已使用或已过期的 `oauth_authorization_codes`。
  3. 删除过期/吊销超过 `oauth_token_retention_days`（默认 7 天）的 access/refresh token。
  4. 删除 `revoked` 且 `revoked_at` 超过 `oauth_agent_retention_days`（默认 30 天），或 `expired` 且最后一条 refresh token 过期/吊销超过同期限的 Agent（外键级联删除残留 token）。
  5. 删除创建超过授权码 TTL 且无任何 token 的未吊销 Agent（放弃的授权流程）。
- 保留期限作为 `Settings` 字段（环境变量可配）：
  - `oauth_token_retention_days: int = 7`
  - `oauth_agent_retention_days: int = 30`
- 审计事件保留，不随清理删除。
- 清理不主动关闭浏览器标签页或强制释放租约（token 失效后请求自然被拒，租约按 TTL 过期）。

## 10. 文档与文案

- `docs/mcp-agent-guide.md`、`docs/detailed-design.md`、`docs/architecture.md`：更新 OAuth 授权不再选浏览器、Agent 绑定管理、错误 action 变更、密码修改选项。
- `landing.js`、`guide.js`、`mcp-guide.html`、`landing.html`、`account-i18n.js`：删除「授权页选择浏览器」描述，改为「授权后在控制台管理 Agent 与浏览器绑定」。
- `oauth-consent.js`、`workspace-console-connections.js`、`workspace-console-account.js` 及对应模板同步改造。

## 11. 测试计划

`abm-server/tests/` 新增 `test_mcp_agents.py`（可拆分为 OAuth 流程、API、清理数组）：

- 授权批准创建 `all` Agent，授权码与签发 token 关联同一 `agent_id`；授权码不再存浏览器字段。
- 同 `(user, client_id)` 再次兑换授权码：旧 Agent 标记 `reauthorized`、旧 token 失效，新 Agent 活跃；不同 `client_id` 不受影响。
- refresh 轮换保留 `agent_id`；Agent 被吊销后 refresh 与 access 均无效。
- 实时改绑：
  - 同一 access token 下把 Agent 从 `all` 改为 `selected`（含/不含当前 Key），浏览器工具允许/拒绝行为随之变化；
  - `selected` 改为空列表后浏览器工具返回 `ABM_CONNECTION_FORBIDDEN` / 无可用连接；
  - 改回 `all` 立即恢复；
  - 已有会话租约与显式 `browserSessionId` 的重选/拒绝行为符合 5.5。
- 控制台 API：列表状态派生、改名、绑定校验（非法 Key、他人 Key、`all` 带 ids）、吊销、删除（活跃拒绝）、权限隔离、CSRF。
- 吊销 API Key 联动清理 `connection_ids`。
- 自助改密：`revoke_agents=true` 吊销全部 Agent/token；`false` 保留；重置密码无条件吊销。
- MCP 工具 `account_change_password`：`revokeAgents=true` 吊销其他 Agent 但保留调用方 Agent 及其 token；`false` 不吊销；已吊销 Agent 的 token 不可用。
- 清理任务：各类过期/吊销数据在保留期后删除、未到期保留、幂等。
- `abm-cloud/tests/test_oauth.py` 与 `test_mcp_integration.py`：移除 token `connection_mode/connection_ids` 断言与授权页传参，改为通过 Agent/控制台 API 设置并断言绑定；补充重新授权替换用例。
- i18n 键完整性检查通过。

验证命令（两个仓库）：

```bash
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

## 12. 验收标准

- 授权页不再出现任何浏览器选择控件，批准后默认 Agent 为「全部浏览器」。
- `/console/connections` 能查看所有 Agent、改名、编辑绑定并立即生效，能吊销/删除。
- 同一客户端重新授权会自动替换旧 Agent；过期/吊销 Agent 会按保留期自动清理。
- 自助改密提供「同时吊销 Agent」选项，默认勾选且行为符合第 8 节。
- 上述测试与 lint 全部通过。
