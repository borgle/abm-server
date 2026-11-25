# ABM (a browser mcp) Server

English | [简体中文](README-zh.md)

ABM is short for **a browser mcp**. This repository is the **open-source core and single-user self-hosted server** for ABM (AGPL-3.0). It securely connects MCP clients to your own browser and ships with a complete AI creation and multi-platform publishing workspace.

## Core capabilities

- **Single-user, self-hosted accounts**: on first launch a single administrator account is created automatically via `ABM_BOOTSTRAP_ADMIN_*`; public sign-up and third-party social login are disabled. Supports Argon2id password authentication, email verification, password reset, session management, data export, and multiple `abm_` API keys.
- **Built-in OAuth 2.1 MCP server**: Streamable HTTP (`/mcp`, `/mcp/public`), Authorization Code + PKCE S256, dynamic client registration, and per-connection authorization policies (`auto` / `pinned` / `allowlist`).
- **Browser extension WebSocket gateway (`abm/1`)**: 23 `browser_*` browser automation tools, concurrent connection management, exclusive session leases (`browserSessionId`), and a reserved high-priority slot for publishing.
- **Dual-channel video delivery (`url` / `bridge`)**: remote URL videos are downloaded directly by the extension; local or Base64 videos are pushed in chunks through a short-lived token (`abm_bridge_*`) and temporary files, and the server never persists video bytes.
- **Creation Studio**: topic radar (parallel multi-engine search with captcha-aware pause and resume), asset library, AI drafting, OpenAI Images-compatible generation and reference-image editing, WeChat inline HTML export, Xiaohongshu 3:4 card export (Playwright rendering), and browser-assisted publishing.
- **Single-user local quotas (`LocalQuotaPolicy`)**: local concurrency limits and content quotas configured through `ABM_LOCAL_*` environment variables (content quota unlimited by default).

> Multi-tenant registration approval, SaaS plans and quotas, third-party social login, and user management/audit dashboards belong to the private hosted edition `abm-cloud` and are not part of this open-source repository.

---

## Directory structure

```text
abm-server/
├── abm_server/
│   ├── main.py                # FastAPI app assembly and lifecycle
│   ├── config.py              # ABM_* environment variable configuration
│   ├── database.py            # SQLite / PostgreSQL async database engine
│   ├── migrate.py             # abm-server-migrate migration CLI
│   ├── editions.py            # Edition capability matrix (single / hosted)
│   ├── quotas.py              # QuotaPolicy protocol and LocalQuotaPolicy
│   ├── tiers.py               # Account tier resolution
│   ├── accounts/              # Account authentication, session management, one-time tokens
│   ├── admin/                 # Encrypted model provider config and system settings
│   ├── api/                   # /api/v1/* HTTP routes
│   ├── api_keys/              # abm_ API key issuance and revocation
│   ├── audit/                 # Audit event recording
│   ├── auth/                  # Password hashing, CSRF, OAuth scope dependencies
│   ├── creation/              # Creation Studio (radar, drafting, image gen, layout rendering, export, publishing)
│   ├── email/                 # Email delivery service (log / smtp)
│   ├── extension_gateway/     # Extension WebSocket gateway and abm/1 protocol
│   ├── mcp/                   # MCP Streamable HTTP and OAuth 2.1 service
│   ├── migrations/            # Alembic database migrations
│   ├── models/                # SQLAlchemy ORM models
│   ├── notices/               # In-app notification service
│   ├── storage/               # Local and S3-compatible object storage
│   ├── tools/                 # Browser tool schema definitions
│   ├── usage/                 # Usage statistics and threshold alerts
│   ├── video/                 # Video job coordination and chunked bridge
│   └── web/                   # Jinja2 templates and frontend static assets
├── docs/                      # Architecture and usage documentation
├── scripts/                   # End-to-end live verification scripts
└── tests/                     # Automated test suite
```

---

## Documentation

See [docs/README.md](docs/README.md) for the full documentation index:
- [System architecture](docs/architecture.md)
- [Detailed design and concurrency boundaries](docs/detailed-design.md)
- [End-to-end data flow](docs/data-flow.md)
- [Creation Studio and media layout guide](docs/creation-studio.md)
- [MCP agent integration guide](docs/mcp-agent-guide.md)
- [Single-user local deployment guide](docs/local-mode.md)
- [UI design system and internationalization](docs/ui-design-system.md)
- [Developer guidelines](AGENTS.md)

---

## Local development and testing

```bash
python -m pip install -e ".[dev,render]"
abm-server-migrate
python -m pytest
python -m ruff check .
abm-server
```

## Docker deployment

```bash
cp .env.docker.example .env
docker compose up -d --build
```

For a quick local HTTP trial:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
```

## License

This project is released as open source under [AGPL-3.0-or-later](LICENSE).
