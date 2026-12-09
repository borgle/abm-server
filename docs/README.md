# ABM Server 文档中心

欢迎查阅 **ABM Server (`abm-server` v2.0)** 技术与架构文档。`abm-server` 是 ABM 体系的开源单用户自托管核心（许可证：`AGPL-3.0-or-later`），提供**通用多渠道内容转译与视觉渲染引擎**、**声明式真浏览器辅助发布工作台**、**Chrome 扩展 WebSocket 网关（`abm/1`）**、**标准 MCP Server（含 OAuth 2.1 + PKCE）**以及**零持久化双通道视频投递桥**。

---

## 文档导航

1. **[系统架构设计 (`architecture.md`)](./architecture.md)**
   - 系统分层拓扑、Open-Core `EditionPlugin` SPI 解耦契约、5 大领域 ORM 模型分层、可插拔分布式协调层（In-Memory / Redis）、常驻 Chromium 渲染池与可观测性设计。
2. **[端到端数据流 (`data-flow.md`)](./data-flow.md)**
   - 单用户启动初始化、浏览器扩展 WebSocket 握手、跨节点 Redis Pub/Sub 工具路由、MCP OAuth 2.1 授权链路、通用多渠道改写/渲染/Playbook 发布流水线与视频双通道投递时序图。
3. **[详细设计与接口契约 (`detailed-design.md`)](./detailed-design.md)**
   - 数据库表结构定义（Alembic `0001`–`0019`）、REST API 端点清单、配置项字典与统一错误码规范。
4. **[通用多渠道创作工作台 (`creation-studio.md`)](./creation-studio.md)**
   - `ChannelManifest` 通用渠道契约、7 个内置渠道预设（小红书 / 公众号 / 知乎 / 视频号 / X Thread / LinkedIn / WordPress）、自定义渠道与 `.abm-channel.json` 导入导出、4 类可插拔渲染引擎（`paged_cards` / `inline_html` / `structured_text` / `storyboard`）、Brand Kit 品牌资产与声明式 DOM 发布剧本（`PlaybookRunner`）。
5. **[单用户本地部署指南 (`local-mode.md`)](./local-mode.md)**
   - `ABM_EDITION=single` 启动流程、环境变量参考、本地配额、常驻渲染池与 Redis 协调层配置。
6. **[MCP 与 AI Agent 接入指南 (`mcp-agent-guide.md`)](./mcp-agent-guide.md)**
   - Claude Code / Cursor / Codex 等客户端通过 `/mcp` 或 `/mcp/public` 接入 46 个浏览器、创作与账号工具的完整配置与工作流示例（`/mcp/public` 仅 1 个自注册工具）。
7. **[Web 控制台与 UI 设计规范 (`ui-design-system.md`)](./ui-design-system.md)**
   - Editorial Studio 视觉规范、色彩 Token、排版层级与响应式工作台布局。
