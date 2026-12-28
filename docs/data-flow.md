# ABM Server 端到端数据流（v2.0）

## 1. 单用户初始化与 Web 登录

```mermaid
sequenceDiagram
    participant Admin as 管理员浏览器
    participant Server as abm-server
    participant DB as SQLite / PostgreSQL

    Note over Server,DB: 启动阶段 (lifespan)
    Server->>Server: load_edition_plugin() -> SingleEditionPlugin 或 HostedEditionPlugin
    Server->>DB: initialize_identity_state()
    DB-->>Server: 若无管理员且配置了 ABM_BOOTSTRAP_ADMIN_*，创建唯一 active 管理员

    Admin->>Server: POST /api/v1/auth/login (email, password)
    Server->>DB: 校验 Argon2id 密码哈希与 ACTIVE 状态
    Server->>DB: 插入 AccountSession (SHA-256 token_hash, csrf_hash)
    Server->>DB: 写入 ABM_ACCOUNT_LOGIN 审计事件
    Server-->>Admin: 200 OK + Set-Cookie (abm_session, abm_csrf)
```

---

## 2. 浏览器扩展 WebSocket 握手与跨 Worker 协调路由

```mermaid
sequenceDiagram
    participant Agent as MCP Client
    participant WorkerA as abm-server Worker A
    participant Redis as CoordinationBackend (Redis)
    participant WorkerB as abm-server Worker B
    participant Ext as Chrome 扩展

    Ext->>WorkerB: WebSocket Connect /ws (Subprotocol: abm.v1)
    Ext->>WorkerB: session.hello (apiKey, browserId)
    WorkerB->>Redis: 注册连接路由 abm:conn:{connectionId} -> workerB
    WorkerB-->>Ext: session.ready (connectionId)

    Agent->>WorkerA: POST /mcp (tools/call: browser_extract_data)
    WorkerA->>Redis: 查询连接所在节点 -> workerB
    WorkerA->>Redis: Pub/Sub 发布 RPC 请求至 abm:node:workerB
    Redis->>WorkerB: 投递 tool.invoke
    WorkerB->>Ext: WebSocket 下发 tool.invoke
    Ext-->>WorkerB: WebSocket 回传 tool.result
    WorkerB->>Redis: Pub/Sub 回传结果至 WorkerA
    WorkerA-->>Agent: 返回 CallToolResult
```

---

## 3. MCP OAuth 2.1 + PKCE 授权链路

```mermaid
sequenceDiagram
    participant Agent as MCP Client (Claude/Cursor)
    participant OAuth as OAuth 2.1 Service
    participant Browser as 用户浏览器
    participant MCP as MCP Service (/mcp)
    participant GW as ExtensionGateway

    Agent->>OAuth: POST /oauth/register (动态客户端注册)
    OAuth-->>Agent: client_id
    Agent->>Browser: 打开 /oauth/authorize?client_id=...&code_challenge=...
    Browser->>OAuth: POST /oauth/authorize (用户确认授权；创建默认全部可用的 MCP Agent)
    OAuth-->>Agent: 302 Redirect 携带 authorization_code
    Agent->>OAuth: POST /oauth/token (code + code_verifier)
    OAuth-->>Agent: access_token + refresh_token
    Browser->>OAuth: 控制台 PATCH /api/v1/mcp-agents/{id} 实时改绑

    Agent->>MCP: POST /mcp (tools/call: browser_open_session)
    MCP->>GW: 分配独占租约 browserSessionId
    GW-->>Agent: {"browserSessionId": "bs_..."}
```

---

## 4. 通用多渠道改写、渲染池导出与声明式 Playbook 辅助发布

```mermaid
sequenceDiagram
    participant User as Web 创作台 / MCP Agent
    participant Studio as Creation Engine
    participant SPI as EditionPlugin (Quota / Credits)
    participant Pool as ChromiumRenderPool / Renderers
    participant Playbook as PlaybookRunner
    participant GW as ExtensionGateway (priority=100)
    participant Ext as 用户本地 Chrome 扩展

    User->>Studio: 1. 保存母稿 (platform="master") 并请求批量改写 [xiaohongshu, wechat, x_thread]
    Studio->>SPI: 校验月度 Token / 每日生成配额 (超限时若非 BYOK 自动尝试扣减 3 积分/次)
    Studio->>Studio: 按 ChannelRegistry 中各渠道的 PromptSpec 生成衍生稿并落盘版本

    User->>Studio: 2. 请求渲染导出 (channel_id="xiaohongshu", style="xhs-editorial")
    Studio->>SPI: check_theme_access() 校验主题权限 + resolve_brand_label() 解析角标
    Studio->>Studio: 加载用户 BrandKit (消毒 accent_color + 追加尾页 CTA)
    Studio->>Pool: PagedCardsRenderer 借用常驻 Chromium Page 槽位渲染 1080x1440 PNG
    Pool-->>Studio: 返回多张 PNG + 打包 ZIP 写入 ObjectStorage

    User->>Studio: 3. 请求一键打开发布台 (channel_id="xiaohongshu")
    Studio->>Playbook: 加载渠道 PublishPlaybook (合并 system_config 热覆盖 + 校验 http/https URL)
    Playbook->>GW: open_session(priority=100) 抢占高优先级预留浏览器槽位
    Playbook->>Ext: Step 1: goto -> creator.xiaohongshu.com
    Playbook->>Ext: Step 2: upload_files -> 自动上传全部渲染好的卡片 PNG
    Playbook->>Ext: Step 3: fill -> 自动填入标题、正文与话题标签
    Playbook-->>User: Step 4: pause_for_human (浏览器停留在待发布页，等待用户最终确认点击)
```

---

## 5. 视频双通道投递与跨节点回源链路

```mermaid
sequenceDiagram
    participant Agent as MCP Client
    participant MCP as MCP Service
    participant Video as VideoService
    participant ObjStore as ObjectStorage
    participant Bridge as /video-bridge 页面
    participant Ext as Chrome 扩展

    Agent->>MCP: browser_stage_video (url 或 base64Data, delivery="auto"|"url"|"bridge")
    MCP->>Video: register_job() 写入本地临时文件并同步备份至 ObjectStorage
    alt URL 直连通道
        Video->>Ext: tool.invoke (chrome_download_video_from_url -> /api/v1/downloads/{job_id})
        Ext->>Video: GET /api/v1/downloads/{job_id} (若当前节点无本地临时文件则自动从 ObjectStorage 回源恢复)
        Ext-->>Video: 下载完成并写入扩展内存暂存区
    else Bridge 字节桥通道
        Bridge->>Video: POST /api/v1/video/bridge-token 换取短期 abm_bridge_* 令牌
        loop 按 20MB 分片拉取并推送
            Bridge->>Video: GET /api/v1/video/jobs/{id}/chunks/{index}
            Bridge->>Ext: chrome.runtime.sendMessage (VIDEO_UPLOAD_START/CHUNK/COMPLETE)
            Bridge->>Video: POST /api/v1/video/jobs/{id}/step 上报进度
        end
    end
    Video->>ObjStore: 投递完成或 30 分钟 TTL 到期后立即清理本地临时文件与对象存储对象
    Video-->>MCP: 返回 staging 结果
```
