# 单用户本地模式部署指南（`ABM_EDITION=single`）

## 1. 模式定位

`abm-server` 默认以 **单用户本地模式（`ABM_EDITION=single`）** 运行，通过 `abm_server.spi.SingleEditionPlugin` 提供零外部商业依赖的完整体验：
- 无需额外部署 `abm-cloud`，整个系统仅需一个管理员账号即可开箱使用。
- 拥有完整的 Web 控制台、**7 大内置渠道 + 无限自定义渠道**、**4 类通用渲染引擎（全部主题免费解锁 + 自由定制品牌角标）**、Chrome 扩展 WebSocket 网关、MCP Server（含 OAuth 2.1）及视频双通道投递能力。
- 自助注册、第三方社交登录与多租户管理后台在此模式下全部关闭。

---

## 2. 快速启动步骤

### 2.1 环境变量配置

```bash
export ABM_EDITION=single
export ABM_DATABASE_URL="sqlite+aiosqlite:///./abm.db"
export ABM_BOOTSTRAP_ADMIN_EMAIL="admin@example.com"
export ABM_BOOTSTRAP_ADMIN_PASSWORD="ChangeMe-StrongPassword123!"
export ABM_BOOTSTRAP_ADMIN_NAME="Local Owner"
export ABM_STORAGE_BACKEND="local"
export ABM_STORAGE_LOCAL_ROOT="./var/storage"
```

### 2.2 启动服务

```bash
uvicorn abm_server.main:app --host 127.0.0.1 --port 18050
```

服务启动时将自动完成：
1. 加载 `SingleEditionPlugin` 并初始化数据库表结构；
2. 若数据库中尚无管理员账号，根据 `ABM_BOOTSTRAP_ADMIN_*` 自动创建唯一活跃管理员；
3. 初始化协调后端（默认 `InMemoryCoordinationBackend`，配置 `ABM_REDIS_URL` 时自动切换 `RedisCoordinationBackend`）；
4. 按需启动 `ChromiumRenderPool` 常驻渲染池并在服务退出时自动回收。

---

## 3. 核心配置项参考

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `ABM_EDITION` | `single` | 发行版模式（`single` 或 `hosted`） |
| `ABM_DATABASE_URL` | `sqlite+aiosqlite:///./abm.db` | 数据库连接串（生产环境推荐 PostgreSQL `postgresql+asyncpg://...`） |
| `ABM_REDIS_URL` | 空（使用内存协调层） | 可选 Redis 地址（如 `redis://127.0.0.1:6379/0`），启用跨 Worker WebSocket 路由、分布式锁与限流 |
| `ABM_RENDER_CONCURRENCY` | `4` | `ChromiumRenderPool` 常驻 Headless Chromium 并发 Page 槽位数 |
| `ABM_METRICS_TOKEN` | 空 | 访问 `/metrics` Prometheus 端点的可选 Bearer Token（未配置时仅允许内网/回环 IP 或 Admin Session 访问） |
| `ABM_LOCAL_MAX_ACTIVE_KEYS` | `10` | 单用户版可同时有效的 API Key 数量（商业版由套餐决定） |
| `ABM_LOCAL_BROWSER_CONNECTIONS` | `5` | 单把 API Key 允许同时在线的 Chrome 扩展连接数 |
| `ABM_LOCAL_BROWSER_SESSIONS` | `3` | 单个浏览器连接允许并行的 MCP 会话租约数 |
| `ABM_LOCAL_RESERVED_PRIORITY_SLOTS` | `1` | 发布等任务预留的高优先级浏览器槽位 |
| `ABM_LOCAL_GENERATIONS_PER_DAY` | `0` | 每日 AI 稿件生成次数上限，`0` 为不限制 |
| `ABM_LOCAL_TOKENS_PER_MONTH` | `0` | 每月 AI Token 消耗上限，`0` 为不限制 |
| `ABM_LOCAL_IMAGES_PER_DAY` | `0` | 每日 AI 生图张数上限，`0` 为不限制 |
| `ABM_LOCAL_IMAGE_MAX_N` | `4` | 单次生图请求的最大张数（固定上限 4） |
| `ABM_LOCAL_STORAGE_BYTES` | `0` | 本地媒体与导出归档总存储上限，`0` 为不限制 |
| `ABM_LOCAL_RESEARCH_PAGES_PER_MONTH` | `0` | 每月深度研究抓取页数上限，`0` 为不限制 |
| `ABM_LOCAL_TOOL_CALLS_PER_MONTH` | `0` | 每把 API Key 每月 MCP 工具调用上限，`0` 为不限制 |
| `ABM_LOCAL_VIDEO_JOBS_PER_MONTH` | `0` | 每月视频中转作业数上限，`0` 为不限制 |
| `ABM_LOCAL_VIDEO_BYTES_PER_MONTH` | `0` | 每月视频中转字节数上限，`0` 为不限制 |

### 3.1 计费、积分与配额边界

- **没有积分与账单能力**：单用户版 `Edition.billing=False`，不提供积分钱包、兑换码、订单与套餐页面；配额耗尽时直接返回 `429`，**不会**通过扣积分继续放行（积分溢出抵扣只存在于 `abm-cloud` 托管版）。
- **内容额度**：`LocalQuotaPolicy` 只读 `ABM_LOCAL_*`；除单次生图张数外全部默认 `0`（不限），可按需开启硬上限。
- **并发额度**：单用户版仍然限流，由 `ABM_LOCAL_BROWSER_CONNECTIONS` / `ABM_LOCAL_BROWSER_SESSIONS` / `ABM_LOCAL_RESERVED_PRIORITY_SLOTS` 控制（扩展网关注册与会话租约时强制执行，超限报 `ABM_CONNECTION_LIMIT`），并受 `ABM_RENDER_CONCURRENCY` 限制渲染并发。
- **MCP 用量额度**：`local` 档位不再复用商业 `free` 档额度（默认曾为每月 1000 次工具调用 / 500 MB 视频 / 10 个视频作业），而由 `ABM_LOCAL_TOOL_CALLS_PER_MONTH` 等独立控制，默认不限；`ABM_QUOTA_ENFORCEMENT=soft` 只告警不拦截。
