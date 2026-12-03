# 单用户本地模式部署指南（`ABM_EDITION=single`）

## 1. 模式定位

`abm-server` 默认以 **单用户本地模式（`ABM_EDITION=single`）** 运行，通过 `abm_server.spi.SingleUserPlugin` 提供零外部商业依赖的完整体验：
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
1. 加载 `SingleUserPlugin` 并初始化数据库表结构；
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
| `ABM_LOCAL_MAX_CONNECTIONS_PER_KEY` | `3` | 单把 API Key 允许同时在线的 Chrome 扩展连接数 |
| `ABM_LOCAL_MAX_SESSIONS_PER_CONNECTION` | `2` | 单个浏览器连接允许并行的 MCP 会话租约数 |
| `ABM_LOCAL_DAILY_GENERATIONS` | `500` | 每日 AI 稿件生成次数上限 |
| `ABM_LOCAL_MONTHLY_TOKENS` | `5000000` | 每月 AI Token 消耗上限 |
| `ABM_LOCAL_DAILY_IMAGES` | `200` | 每日 AI 生图张数上限 |
| `ABM_LOCAL_STORAGE_BYTES` | `5368709120` (5 GB) | 本地媒体与导出归档总存储空间上限 |
