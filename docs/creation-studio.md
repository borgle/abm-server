# 通用多渠道创作工作台、渲染引擎与声明式发布（Creation Studio v2.0）

## 1. 产品定位：一稿多生，任意渠道可扩展

ABM Creation Studio v2.0 不再局限于单一平台，而是构建了一套**通用多渠道内容转译、视觉渲染与真浏览器辅助发布引擎**：
- **开箱即用**：内置 **7 大主流渠道预设包**（小红书图文、微信公众号、知乎专栏、微信视频号、X/Twitter 推文串、LinkedIn 职场帖、WordPress/Ghost 博客），特定人群无需任何配置即可直接使用。
- **无限扩展**：任何用户均可通过 `ChannelManifest` 定义自己的目标渠道（绑定任意改写 Prompt、画布比例、渲染器与 DOM 自动填表剧本），并支持导出为 `.abm-channel.json` 在社区或团队间一键分享导入。

---

## 2. 通用渠道契约 (`ChannelManifest`) 与内置预设矩阵

每个渠道由一份结构化的 `ChannelManifest` 定义（位于 `abm_server/creation/channels/manifest.py`）：

```json
{
  "channel_id": "instagram_carousel",
  "display_name": "Instagram 4:5 Carousel",
  "category": "visual_cards",
  "icon": "instagram",
  "prompt_spec": {
    "role": "Instagram 视觉内容主编",
    "guidelines": "首张强视觉钩子标题，每页一个核心观点，结尾引导收藏与评论。",
    "title_max_length": 60,
    "body_max_length": 2200,
    "max_tags": 10
  },
  "render_spec": {
    "renderer": "paged_cards",
    "default_style": "xhs-editorial",
    "aspect_ratio": "4:5",
    "width": 1080,
    "height": 1350
  },
  "publish_playbook": {
    "editor_url": "https://www.instagram.com/",
    "steps": [
      {"action": "goto", "url": "https://www.instagram.com/"},
      {"action": "pause_for_human", "note": "请检查图片与文案后点击发布"}
    ]
  }
}
```

### 2.1 内置 7 大渠道预设包 (`abm_server/creation/channels/presets.py`)

| `channel_id` | 渠道名称 | 默认渲染器 (`renderer`) | 默认画布 / 规格 | 发布剧本入口 (`editor_url`) |
|---|---|---|---|---|
| `xiaohongshu` | 小红书图文 | `paged_cards` | `3:4` (`1080x1440`) 封面+内页 PNG 卡片 | `https://creator.xiaohongshu.com/publish/publish` |
| `wechat` | 微信公众号 | `inline_html` | AST 内联样式 HTML + 独立图片资源包 | `https://mp.weixin.qq.com/` |
| `zhihu` | 知乎专栏 | `structured_text` | 结构化长文 Markdown + 导语摘要 | `https://zhuanlan.zhihu.com/write` |
| `shipinhao` | 微信视频号 | `storyboard` | 分镜表格 (`storyboard.md`) + 提词稿 (`teleprompter.txt`) | `https://channels.weixin.qq.com/platform/post/create` |
| `x_thread` | X (Twitter) Thread | `structured_text` | 按 `---` 切分的推文串（单条 ≤ 280 字符） | `https://x.com/compose/post` |
| `linkedin` | LinkedIn Post | `structured_text` | 职场洞察短段落排版（≤ 3000 字符） | `https://www.linkedin.com/feed/` |
| `wordpress` | WordPress / Ghost | `structured_text` | 含 YAML Frontmatter 的 SEO Markdown | `https://wordpress.com/post` |

---

## 3. 四大可插拔通用渲染引擎 (`abm_server/creation/renderers/`)

### 3.1 `paged_cards`（多比例分页视觉卡片渲染器）
- **适用场景**：小红书（`3:4`）、Instagram（`4:5` 或 `1:1`）、YouTube/B 站封面（`16:9`）、TikTok/竖屏图文（`9:16`）。
- **核心能力**：
  - 将 Markdown 解析为结构化 `Block` 序列，智能计算分页高度，生成封面卡片（`01-cover.png`）与正文卡片（`02-card.png`...）。
  - 支持注入 `BrandKit` 的品牌强调色（`--abm-accent`，经 `sanitize_css_color` 严格白名单消毒）、作者标识与尾页 CTA。
  - **常驻渲染池加速**：通过 `ChromiumRenderPool` 复用常驻 Headless Chromium Page 槽位，避免每次导出冷启动浏览器进程。
- **主题体系**：
  - 开源核心内置 3 套通用卡片主题：`xhs-paper`（纸感杂志）、`xhs-ink`（极简墨黑）、`xhs-grid`（现代网格）。
  - 商业扩展包（`abm-cloud`）通过 SPI 注入 5 套高级视觉主题：`xhs-memo`、`xhs-editorial`、`xhs-terminal`、`xhs-sage`、`xhs-poster`。

### 3.2 `inline_html`（富文本内联排版渲染器）
- **适用场景**：微信公众号、Substack、飞书/语雀富文本粘贴。
- **核心能力**：
  - 基于 `markdown-it-py` (`html=False`) 解析 AST 并为所有标签注入内联 `style="..."` 属性，彻底屏蔽富文本编辑器对 `<style>` 标签的剥离。
  - 自动拼接 `BrandKit.wechat_signature_md` 签名档（经 AST 解析与 `html.escape()` 转义，杜绝存储型 XSS）。
- **主题体系**：
  - 开源核心内置 `default` 主题；商业扩展包通过 SPI 注入 `wechat-magazine`（杂志风）与 `wechat-tech`（科技蓝）主题。

### 3.3 `structured_text`（结构化长文 / 推文串渲染器）
- **适用场景**：知乎专栏、X Thread、LinkedIn、WordPress / Ghost / Hugo 静态博客。
- **核心能力**：
  - 支持标准 Markdown、按 `---` 分隔的多段 Thread 拆分校验，以及自动生成 YAML Frontmatter（`title`, `tags`, `channel`）。

### 3.4 `storyboard`（短视频分镜与提词器渲染器）
- **适用场景**：微信视频号、抖音、YouTube Shorts、Reels 脚本创作。
- **核心能力**：
  - 输出结构化分镜脚本 `storyboard.md`、纯口播台词提词文件 `teleprompter.txt` 以及配套的竖屏/横屏封面图，打包为一键可下载的 ZIP 归档。

---

## 4. 品牌视觉套件 (`BrandKit`)

每个用户可配置一套全局 `CreationBrandKit`（通过 `/api/v1/creation/brand-kit` 或 MCP 工具 `creation_get_brand_kit` / `creation_update_brand_kit` 管理）：
- `display_name` / `handle`：创作者名称与账号标识（如 `@IndieCreator`）。
- `accent_color`：品牌主色调（仅允许合法的 `#rgb`/`#rrggbb`、`rgb(...)`、`hsl(...)` 或标准颜色名）。
- `brand_label`：卡片底部水印角标（托管版 `Free` 档强制显示 `"ABM"`，`Pro`/`Max` 或单用户版可自定义或清空去水印）。
- `xhs_cta_footer`：视觉卡片尾页固定引导语（自动追加到 `paged_cards` 末尾）。
- `wechat_signature_md`：富文本文章尾部固定签名档 Markdown（自动追加到 `inline_html` 末尾）。

---

## 5. 声明式真浏览器辅助发布 (`PlaybookRunner`)

### 5.1 为什么采用“声明式剧本 + 人工终审”
1. **零封号风险**：复用用户本机 Chrome 的真实登录态与指纹，服务端不触碰任何平台 Cookie。
2. **安全沙箱**：所有渠道的 `editor_url` 与 `goto` 步骤强制校验 `http://` 或 `https://` 协议，严禁 `javascript:`、`file:`、`chrome:` 等危险协议注入。
3. **热更新容灾**：当目标社交平台前端改版导致 DOM 选择器变化时，管理员只需在 `system_config` 表写入 `playbook_override:{channel_id}` 即可秒级热更新选择器，无需重新发版。

### 5.2 支持的 9 种 Playbook 动作原语

| 动作 (`action`) | 参数示例 | 对应底层扩展能力 |
|---|---|---|
| `goto` | `{"url": "https://..."}` | `browser_navigate` |
| `wait_for` | `{"selector": ".editor", "timeout_ms": 10000}` | 轮询 DOM 选择器就绪 |
| `upload_files` | `{"selector": "input[type=file]", "source": "export.images"}` | `browser_upload_file` 将渲染好的卡片 PNG 直接注入文件上传控件 |
| `fill` | `{"selector": "input.title", "value": "{{ asset.title }}"}` | 向输入框或 `contenteditable` 元素填入文本并触发 `input`/`change` 事件 |
| `paste_html` | `{"selector": ".ProseMirror", "source": "export.html"}` | 向富文本编辑器注入内联排版 HTML |
| `click` | `{"selector": "button.next"}` | 点击目标 DOM 元素 |
| `press_key` | `{"key": "Enter"}` | 触发键盘按键事件 |
| `sleep` | `{"ms": 800}` | 等待页面动画或异步上传完成 |
| `pause_for_human` | `{"note": "已自动填入标题、正文与卡片，请确认后点击发布"}` | 停留在创作者后台页面，将最终发布控制权交给用户 |
