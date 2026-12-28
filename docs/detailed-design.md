# ABM Server 详细设计与接口契约（v2.0）

## 1. 数据库表结构与迁移链（SQLAlchemy 2.0 + Alembic `0001`–`0020`）

### 1.1 身份与安全域 (`abm_server/models/identity.py`)
- **`users`**：`id` (PK), `email` (Unique), `display_name`, `password_hash` (Argon2id), `role` (`admin`|`user`), `status` (`pending`|`active`|`disabled`), `plan_code` (`free`|`pro`|`max`), `plan_expires_at`, `email_verified_at`, `approved_at`, `approved_by`.
- **`account_sessions`**：`id` (PK), `user_id` (FK), `token_hash` (Unique SHA-256), `csrf_hash` (SHA-256), `ip_address`, `user_agent`, `expires_at`, `revoked_at`.
- **`api_keys`**：`id` (PK), `user_id` (FK), `name`, `key_prefix`, `key_hash` (Unique SHA-256), `status` (`active`|`revoked`), `last_used_at`.
- **`account_tokens`**：`id` (PK), `user_id` (FK), `kind` (`email_verification`|`password_reset`), `token_hash` (Unique), `expires_at`, `used_at`.
- **`external_identities` / `social_login_states` / `social_pending_registrations`**：第三方社交身份关联与 PKCE + 双因子 State 防护表。
- **`settings` & `account_audit_events`**：系统全局键值配置与不可篡改安全审计日志。

### 1.2 OAuth 2.1 与用量域 (`abm_server/models/oauth.py`, `usage.py`)
- **`mcp_agents` / `oauth_clients` / `oauth_authorization_codes` / `oauth_access_tokens` / `oauth_refresh_tokens`**：MCP OAuth 2.1 动态客户端注册、PKCE 授权码与 MCP Agent 绑定表（`connection_mode` = `all`|`selected`，API Key 粒度，改绑实时生效）。
- **`usage_daily` / `usage_alerts`**：按 `(user_id, day)` 聚合的 MCP 工具调用计数、创作生成、AI Token、采集页数及每日告警记录。

### 1.3 通用多渠道创作域 (`abm_server/models/creation.py`)
- **`creation_channels`（v2.0 新增）**：用户自定义渠道表。
  - `id` (PK), `user_id` (FK), `channel_id` (与 `user_id` 联合唯一), `display_name`, `category`, `icon`, `enabled`, `manifest_json` (完整 `ChannelManifest` JSON), `created_at`, `updated_at`.
- **`creation_brand_kits`（v2.0 新增）**：用户品牌视觉资产表。
  - `id` (PK), `user_id` (Unique FK), `display_name`, `handle`, `accent_color` (经 `sanitize_css_color` 消毒), `brand_label`, `logo_media_id`, `xhs_cta_footer`, `wechat_signature_md`.
- **`creation_projects` / `creation_assets` / `creation_asset_versions`**：创作项目、多渠道稿件（`platform` 支持 `master`、7 个内置渠道及任意自定义 `channel_id`）及历史版本快照。
- **`creation_media` / `creation_exports`**：图片素材（上传/AI 生图/比例裁切）与多渲染器导出归档包（`target` 支持 `paged_cards`、`inline_html`、`structured_text`、`storyboard` 及兼容别名 `xhs_cards`/`wechat_html`）。
- **`creation_research_jobs` / `creation_job_events` / `creation_sources` / `creation_publications` / `system_config`**：选题雷达采集任务、发布回执与系统动态配置（含 `playbook_override:{channel_id}` 热更新剧本）。

### 1.4 商业计费与积分账本域 (`abm_server/models/billing.py`)
- **`user_credit_wallets`（v2.0 新增）**：`user_id` (PK), `balance` (非负整数积分余额), `lifetime_granted`, `lifetime_spent`.
- **`credit_ledger_entries`（v2.0 新增）**：`id` (PK), `user_id` (FK), `delta` (正负变动值), `balance_after`, `reason` (`signup_bonus`|`redemption_code`|`credit_pack`|`referral_bonus`|`ai_repurpose`|`ai_generation`|`ai_image`|`admin_grant`), `reference_type`, `reference_id`, `meta_json`.
- **`redemption_codes`（v2.0 新增）**：`id` (PK), `code_hash` (Unique SHA-256), `code_Hint`, `batch_name`, `grant_plan_code`, `grant_days`, `grant_credits`, `max_uses`, `used_count`, `used_by_user_id`, `used_at`, `expires_at`.
- **`billing_orders`（v2.0 新增）**：`id` (PK), `order_no` (Unique), `user_id` (FK), `sku_type`, `sku_code`, `amount_cents`, `currency`, `status` (`pending`|`paid`|`refunded`|`canceled`), `payment_channel`, `external_trade_no`, `grant_plan_code`, `grant_days`, `grant_credits`, `paid_at`.

---

## 2. REST API 端点总览 (`/api/v1`)

### 2.1 认证、账号与网关 (`/api/v1/auth/*`, `/api/v1/keys/*`, `/api/v1/connections/*`)
- `POST /api/v1/auth/login` / `POST /api/v1/auth/logout` / `GET /api/v1/auth/me`
- `POST /api/v1/auth/password` / `POST /api/v1/auth/password-reset/request` / `POST /api/v1/auth/password-reset/confirm`
- `GET /api/v1/keys` / `POST /api/v1/keys` / `DELETE /api/v1/keys/{key_id}`
- `GET /api/v1/connections` / `GET /api/v1/usage` / `GET /api/v1/audit`

### 2.2 通用渠道管理、Channel Hub 与 Brand Kit (`/api/v1/creation/*`)
- `GET /api/v1/creation/channels`：列出全部可用渠道（7 个内置预设 + 当前用户自定义渠道）。
- `GET /api/v1/creation/channels/{channel_id}`：获取指定渠道的完整 `ChannelManifest`。
- `POST /api/v1/creation/channels`：创建或更新自定义渠道（受 `plugin.custom_channels_limit` 配额约束，且强制校验 `editor_url` 为 `http/https`）。
- `DELETE /api/v1/creation/channels/{channel_id}`：删除自定义渠道（内置预设不可删除）。
- `POST /api/v1/creation/channels/import`：导入 `.abm-channel.json` 渠道定义包。
- `GET /api/v1/creation/channels/{channel_id}/export`：导出渠道为标准化 `.abm-channel.json`。
- `GET /api/v1/creation/brand-kit` & `PUT /api/v1/creation/brand-kit`：查询与更新用户全局 `BrandKit`（含 CSS 颜色安全消毒）。

### 2.3 创作资产、一稿多渠道改写、渲染导出与 Playbook 发布
- `GET /api/v1/creation/assets` / `POST /api/v1/creation/assets` / `PATCH /api/v1/creation/assets/{asset_id}`
- `POST /api/v1/creation/assets/{asset_id}/repurpose`：将母稿转译为指定 `channel_id` 的衍生稿（月度配额耗尽时自动尝试扣减 3 积分）。
- `POST /api/v1/creation/assets/{asset_id}/repurpose-batch`：将一篇母稿批量转译为多个目标渠道衍生稿。
- `POST /api/v1/creation/media/upload` / `POST /api/v1/creation/assets/{asset_id}/images/generate`（配额耗尽时按 10 积分/张溢出抵扣，`storage_bytes` 硬上限不可用积分绕过）。
- `POST /api/v1/creation/assets/{asset_id}/exports`：调用渠道绑定的渲染器（`paged_cards` / `inline_html` / `structured_text` / `storyboard`）生成预览与 ZIP 归档包。
- `POST /api/v1/creation/assets/{asset_id}/publish/open`：通过 `PlaybookRunner` 抢占 `priority=100` 浏览器会话并执行渠道声明式 DOM 自动填表剧本。

### 2.4 可观测性与健康检查
- `GET /healthz`：检查数据库与网关健康状态。
- `GET /metrics`：Prometheus 格式指标端点（仅限回环/内网 IP、`ABM_METRICS_TOKEN` Bearer Token 或已登录 Admin Session 访问）。

---

## 3. 统一错误响应规范

所有错误统一返回 `{"error": {"code": "ABM_...", "message": "...", "details": {...}}}`：

| 错误码 | HTTP 状态码 | 触发场景 |
|---|---|---|
| `ABM_UNAUTHORIZED` / `ABM_CSRF_INVALID` | `401` / `403` | 未登录、令牌无效或写请求缺少有效 `X-CSRF-Token` |
| `ABM_QUOTA_EXCEEDED` | `429` | 套餐配额耗尽且积分钱包余额不足以抵扣（或自定义渠道数量达上限） |
| `ABM_CREATION_STORAGE_FULL` | `413` | 媒体/导出存储空间超出套餐硬上限（不可使用积分绕过） |
| `ABM_PLAN_UPGRADE_REQUIRED` | `403` | Free 用户请求了 Pro/Max 专属排版主题 |
| `ABM_WEBHOOK_INVALID_SIGNATURE` | `401` | 支付 Webhook HMAC-SHA256 签名缺失或校验失败 |
| `ABM_INVALID_SKU` | `400` | 下单请求的 `sku_code` 不在服务端权威 `SKU_CATALOG` 中 |
| `ABM_CODE_INVALID` / `ABM_CODE_ALREADY_USED` | `400` / `409` | 兑换码无效、过期或已被原子核销 |
| `ABM_NO_BROWSER_CONNECTED` | `503` | 当前无在线 Chrome 扩展连接，无法执行自动化剧本 |
