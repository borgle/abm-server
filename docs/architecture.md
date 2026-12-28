# ABM Server 架构设计（v2.0 通用多渠道引擎与分布式协调架构）

## 1. 架构定位与设计原则

`abm-server` 是 ABM 的开源核心服务端（`AGPL-3.0-or-later`）。在 v2.0 架构中，系统围绕以下五大工程原则构建：

1. **严格的 Open-Core SPI 物理反转（Zero Reverse Dependency）**：
   - `abm-server` 代码库中 **0 处** 导入 `abm_cloud`。
   - 所有多租户、套餐计费、积分抵扣、高级主题门禁与社交登录能力均通过 `abm_server/spi.py` 定义的 `EditionPlugin` 协议接口抽象，并在启动期由 Python 标准 Entry Points（`abm.edition_plugins`）动态发现加载。
2. **渠道无关的插件化内容引擎（Channel-Agnostic Content Engine）**：
   - 摒弃针对单一社交平台的硬编码逻辑，抽象出三大正交原语：**渠道契约（`ChannelManifest`）**、**可插拔渲染器（`RendererPlugin`）** 与 **声明式发布剧本（`PublishPlaybook`）**。
   - 内置小红书、微信公众号、知乎专栏、微信视频号、X (Twitter) Thread、LinkedIn Post、WordPress/Ghost 等 **7 个开箱即用预设包**，同时支持用户通过 UI、REST API、MCP 或 `.abm-channel.json` 文件无限扩展自定义渠道。
3. **客户端真实浏览器执行（Local Browser Execution）**：
   - 服务端不托管用户社交平台 Cookie 或账号密码。所有网页采集与发布填表均通过 WebSocket `abm/1` 协议下发至用户本地已登录的 Chrome 扩展执行，最后一步由人工确认发布（Assistive Publish）。
4. **水平扩展与可插拔协调层（Pluggable Distributed Coordination）**：
   - 抽象 `CoordinationBackend` 接口：单机模式默认使用零外部依赖的 `InMemoryCoordinationBackend`；多实例生产环境配置 `ABM_REDIS_URL` 后无缝切换至 `RedisCoordinationBackend`（支持跨 Worker WebSocket RPC 路由、分布式锁与原子滑动窗口限流）。
5. **常驻 Chromium 渲染池与零持久化视频桥**：
   - `ChromiumRenderPool` 在 FastAPI `lifespan` 生命周期内复用常驻 Headless Chromium 实例与 Page 队列，将多比例视觉卡片渲染耗时从秒级冷启动降至百毫秒级。
   - 视频投递完即焚（或 TTL 到期清理），支持跨节点 `ObjectStorage` 临时回源恢复。

---

## 2. 系统总体分层架构图

```mermaid
graph TB
    subgraph Clients["客户端接入层"]
        WebUI["Web 控制台与多渠道创作台<br/>(/console/*, /creation/*)"]
        MCPClient["AI Agent / MCP 客户端<br/>(Claude / Cursor / Codex)"]
        ExtClient["Chrome 浏览器扩展<br/>(MV3 / WebSocket abm/1)"]
        BridgePage["同源视频桥页面<br/>(/video-bridge)"]
    end

    subgraph Core["abm-server 核心服务 (FastAPI)"]
        Auth["认证与安全层<br/>Cookie+CSRF / API Key / OAuth 2.1 PKCE"]
        SPI["发行版插件桥 (abm_server.spi)<br/>SingleEditionPlugin | HostedEditionPlugin"]
        Coord["协调后端 (abm_server.coordination)<br/>InMemory | Redis Pub/Sub + Lock + RateLimit"]
        GW["扩展网关 (ExtensionGateway)<br/>多浏览器连接池 / 会话租约 / 优先级预留槽"]
        MCP["MCP 服务 (/mcp, /mcp/public)<br/>24 browser_* + 10 creation_* + 7 account/api_key_*"]
        Video["视频投递服务 (VideoService)<br/>URL 直连 / Bridge 20MB 分片 / 跨节点回源"]
        Obs["可观测性 (Observability)<br/>/metrics (受保护) + /healthz"]
    end

    subgraph CreationEngine["通用多渠道内容与自动化引擎 (abm_server.creation)"]
        Registry["ChannelRegistry & Channel Hub<br/>7 个内置预设 + 用户自定义渠道 (.abm-channel.json)"]
        Compose["AI 改写与批量分发引擎<br/>Master Asset -> 多渠道并发转译 + 双轨配额/积分门禁"]
        Renderers["4 类通用渲染器 + ChromiumRenderPool<br/>paged_cards | inline_html | structured_text | storyboard"]
        BrandKit["BrandKit 品牌视觉套件<br/>句柄 / 强调色(CSS消毒) / 水印 / 渠道签名档"]
        Playbook["声明式发布剧本引擎 (PlaybookRunner)<br/>9 种 DOM 原语 + system_config 热更新"]
    end

    subgraph Storage["持久化与外部依赖"]
        DB[("SQLite (单机) / PostgreSQL (生产)<br/>5 大领域模型模块 / Alembic 0001-0019")]
        ObjStore[("ObjectStorage<br/>Local 磁盘 / S3 兼容对象存储")]
    end

    WebUI --> Auth
    MCPClient --> Auth
    ExtClient <-->|"WebSocket /ws (abm/1)"| GW
    BridgePage --> Video

    Auth --> SPI
    Auth --> MCP
    Auth --> CreationEngine
    MCP --> GW
    MCP --> CreationEngine
    MCP --> Video
    GW <--> Coord
    CreationEngine --> Registry
    CreationEngine --> Compose
    CreationEngine --> Renderers
    CreationEngine --> BrandKit
    CreationEngine --> Playbook
    Playbook --> GW
    Core --> DB
    CreationEngine --> ObjStore
    Video --> ObjStore
```

---

## 3. 核心架构模块详解

### 3.1 Open-Core SPI 插件契约 (`abm_server/spi.py`)

`abm-server` 通过 `EditionPlugin` Protocol 定义所有与发行版相关的策略钩子，并通过 `load_edition_plugin(edition_name)` 解析：

- **`ABM_EDITION=single`（默认）**：加载内置 `SingleEditionPlugin`。
  - 单管理员运行，禁止自助注册。
  - 配额由 `LocalQuotaPolicy`（读取 `ABM_LOCAL_*` 环境变量）控制。
  - 模型绑定读取 `creation_config.local`；所有内置与扩展排版主题全部解锁，允许自由修改或隐藏品牌角标，自定义渠道数量无上限（`None`）。
- **`ABM_EDITION=hosted`**：通过 `importlib.metadata.entry_points(group="abm.edition_plugins")` 加载 `abm-cloud` 注册的 `HostedEditionPlugin`。
  - 提供多用户注册审批、5 方社交登录、`free`/`pro`/`max` 三档套餐、积分钱包溢出抵扣（AI 文本 3 积分、AI 生图 10 积分/张）、兑换码与订单 Webhook 闭环。

### 3.2 领域驱动的 ORM 模型分层 (`abm_server/models/`)

原单文件模型已按业务领域拆分为 5 个内聚模块（并在 `abm_server/models/__init__.py` 统一导出，保持 100% 向后兼容）：

| 模块文件 | 负责的实体模型 |
|---|---|
| `models/base.py` | `Base`, `utcnow`, 枚举类型（`UserRole`, `UserStatus`, `ApiKeyStatus`, `ConnectionMode`, `TokenKind`） |
| `models/identity.py` | `User`, `AccountSession`, `ApiKey`, `Setting`, `AccountAuditEvent`, `AccountToken`, `AccountNotice`, `ExternalIdentity`, `SocialLoginState`, `SocialPendingRegistration` |
| `models/oauth.py` | `McpAgent`, `OAuthClient`, `OAuthAuthorizationCode`, `OAuthAccessToken`, `OAuthRefreshToken` |
| `models/usage.py` | `UsageDaily`, `UsageAlert` |
| `models/creation.py` | `CreationProject`, `CreationAsset`, `CreationAssetVersion`, `CreationResearchJob`, `CreationJobEvent`, `CreationSource`, `CreationPublication`, `SystemConfig`, `CreationMedia`, `CreationExport`, **`CreationChannel`**, **`CreationBrandKit`** |
| `models/billing.py` | **`UserCreditWallet`**, **`CreditLedgerEntry`**, **`RedemptionCode`**, **`BillingOrder`** |

### 3.3 通用渠道契约 (`ChannelManifest`) 与内置预设包

每个渠道由标准化的 `ChannelManifest` 描述（`abm_server/creation/channels/manifest.py`）：

1. **`prompt_spec` (`PromptSpec`)**：定义 AI 转译的系统角色、结构规范、标题/正文字数上限、推荐标签数与输出格式。
2. **`render_spec` (`RenderSpec`)**：指定绑定的渲染器类型（`paged_cards` / `inline_html` / `structured_text` / `storyboard`）、默认主题、画布宽高（如 `1080x1440`、`1080x1350`、`1080x1080`、`1920x1080`、`1080x1920`）与分页参数。
3. **`publish_playbook` (`PublishPlaybook`)**：定义目标平台创作者后台 `editor_url`（强制校验 `http://` 或 `https://`）、所需产物类型及声明式 DOM 自动化步骤序列。

系统内置 **7 个渠道预设**（`abm_server/creation/channels/presets.py`）：
- `xiaohongshu`（小红书图文：3:4 视觉卡片 + 创作者中心自动上传图片与填表）
- `wechat`（微信公众号：AST 内联富文本 HTML + 公众号后台注入）
- `zhihu`（知乎专栏：结构化长文 + 知乎专栏编辑器自动填表）
- `shipinhao`（微信视频号：分镜脚本 + 提词稿 + 封面 + 视频号助手打开）
- `x_thread`（X / Twitter Thread：`---` 分段推文串 + X 发推框引导）
- `linkedin`（LinkedIn Post：职场洞察排版 + LinkedIn 发帖引导）
- `wordpress`（WordPress / Ghost Blog：带 YAML Frontmatter 的 SEO Markdown 导出）

### 3.4 四大可插拔渲染引擎与常驻 Chromium 渲染池

1. **`paged_cards` (`PagedCardsRenderer`)**：
   - 支持任意画布比例（`3:4`、`4:5`、`1:1`、`16:9`、`9:16`）与自定义 CSS 变量（自动通过 `sanitize_css_color()` 消毒防范 CSS/XSS 注入）。
   - 底层依托 **`ChromiumRenderPool` (`abm_server/creation/render_pool.py`)**：在进程生命周期内维护常驻 Headless Chromium 实例与并发 Page 槽位（`ABM_RENDER_CONCURRENCY`，默认 4），每次渲染完毕自动清空 DOM 与上下文，在 FastAPI `lifespan` 关闭时优雅回收进程；未安装 Playwright/Chromium 时返回结构化 `503 ABM_CREATION_RENDER_UNAVAILABLE`，引导安装运行环境后重试，不进行纯 Pillow 版式降级绘制。
2. **`inline_html` (`InlineHtmlRenderer`)**：
   - 基于 `markdown-it-py` (`html=False`) 解析 AST 并生成 100% 内联 CSS 的富文本 HTML，天然兼容微信公众号等严苛过滤外部样式表的编辑器。
3. **`structured_text` (`StructuredTextRenderer`)**：
   - 输出结构化 Markdown、按 `---` 拆分的推文串 JSON/TXT 或带 YAML Frontmatter 的博客文章包。
4. **`storyboard` (`StoryboardRenderer`)**：
   - 将视频脚本拆分为结构化分镜表格（时间轴 / 画面 / 台词 / 镜头指令）、口播提词纯文本（`teleprompter.txt`）与封面卡片。

### 3.5 声明式 DOM 发布剧本引擎 (`PlaybookRunner`)

`abm_server/creation/playbook.py` 将浏览器发布自动化从硬编码 JS 升级为安全的声明式步骤执行器：
- **支持 9 种原子动作**：`goto`、`wait_for`、`upload_files`、`fill`、`paste_html`、`click`、`press_key`、`sleep`、`pause_for_human`。
- **模板变量安全插值**：支持 `{{ asset.title }}`、`{{ asset.body }}`、`{{ asset.tags }}`、`{{ export.images }}`、`{{ export.html }}`。
- **运营期热修复**：支持管理员在 `system_config` 表中写入 `playbook_override:{channel_id}`，无需重启服务即可在线热更新任意渠道的 DOM 选择器剧本。
- **高优先级会话抢占**：发布固定使用 `priority=100` 请求网关租约，即使普通采集任务占满常规槽位，仍可使用 `reserved_priority_slots` 预留通道立即唤起浏览器。

### 3.6 可插拔分布式协调层 (`abm_server/coordination/`)

- **`InMemoryCoordinationBackend`**：单进程默认实现，基于 `asyncio.Lock` 与内存滑动窗口。
- **`RedisCoordinationBackend`**：配置 `ABM_REDIS_URL` 时自动启用：
  - **分布式滑动窗口限流**：基于 Redis ZSET（使用 `uuid4().hex` 作为唯一成员防同毫秒碰撞）实现跨实例精准限流。
  - **分布式互斥锁**：基于 `SET NX PX` + Lua 脚本原子校验释放。
  - **跨节点 WebSocket 路由**：在 `ExtensionGateway` 中注册在线连接路由表（`abm:conn:{connection_id}` -> `node_id`）；当 MCP 请求落到 Worker A 而浏览器扩展连接在 Worker B 时，自动通过 Redis Pub/Sub 转发 `tool.invoke` 并回传 `tool.result`。

### 3.7 可观测性与安全加固 (`abm_server/observability.py`)

- **Prometheus `/metrics` 端点**：暴露活跃 WebSocket 连接数、工具调用耗时直方图、渲染耗时与配额拒绝计数器。
- **严格访问控制**：`/metrics` 仅允许回环/私网 IP（`127.0.0.1`、`::1`、`10.x`、`172.16-31.x`、`192.168.x`）、携带 `ABM_METRICS_TOKEN` Bearer Token 或持有有效 Admin Session Cookie 的请求访问，阻断公网信息泄露。
- **`/healthz` 深度健康探针**：实时返回数据库连通性与网关状态。
