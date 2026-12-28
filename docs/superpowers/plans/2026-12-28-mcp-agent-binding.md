# MCP Agent Binding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move MCP browser binding out of OAuth consent into a manageable `McpAgent` entity with live console editing, revocation, and cleanup.

**Architecture:** A new `mcp_agents` table owns name, binding (`all` / `selected` API Key ids), and lifecycle. OAuth codes/access/refresh tokens reference `agent_id`; each `/mcp` request resolves the binding live from the Agent row. Console REST endpoints and the existing `/console/connections` page expose list/rename/rebind/revoke/delete; daily maintenance prunes dead rows. No backward compatibility is kept (unreleased).

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0 async, Alembic (SQLite + PostgreSQL), Pydantic Settings, vanilla ES modules and Jinja templates, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-28-mcp-agent-binding-design.md`

## Global Constraints

- Python package `abm_server`; business errors `ABM_*`; MCP tool descriptions/errors English; Web copy only `zh` / `en`.
- Every user-visible string in workspace/consent pages goes through `data-i18n` and has both `en` and `zh` entries (`workspace-i18n.js`, `account-i18n.js`).
- Cookie-authenticated writes require `require_csrf`; ownership checks must hide other users' resources (404).
- Localization/API error messages: English for API/OAuth/MCP; UI translations live only in the two i18n JS files.
- Migrations must work on SQLite (`batch_alter_table`) and PostgreSQL. No backfill: migration deletes existing OAuth codes/tokens/pending rows and drops old binding columns.
- Run from `abm-server`: `python -m pytest`, `python -m ruff check .`, `python -m ruff format --check .`; from `abm-cloud`: same commands.
- Before Task 1 create a branch: `git checkout -b feat/mcp-agent-binding` in `abm-server` (and in `abm-cloud` when editing its tests).

## Review Focus

1. Editing a revoked/expired Agent or racing refresh rotation: inactive edit must return 409; a revoked Agent must never be resurrected or refreshable.
2. Cross-user access: PATCH/DELETE on another user's Agent id returns 404; binding another user's API Key returns 400; GET never leaks foreign agents/keys.
3. Revoking an API Key referenced by Agents: binding is pruned in the same transaction; an emptied `selected` list means "no browser", never "all".
4. Malformed JSON / wrong types (`connectionIds` string, blank name, mode `pinned`, `all` with ids): return 400 `ABM_VALIDATION_ERROR` and leave the row unchanged.
5. Cleanup boundaries: recently expired Agent kept; expired Agent's tokens kept until Agent retention so expiry timing survives; active Agent old tokens pruned; abandoned tokenless Agent removed only after auth-code TTL.

---

### Task 1: Schema, Models, and Migration

**Files:**
- Modify: `abm_server/models/oauth.py`
- Modify: `abm_server/models/__init__.py`
- Create: `abm_server/migrations/versions/20261228_0020_mcp_agents.py`
- Test: `tests/test_mcp_agents.py`

**Interfaces:**
- Consumes: none.
- Produces: ORM `McpAgent(id, user_id, client_id, name, connection_mode, connection_ids, created_at, updated_at, last_used_at, revoked_at, revoked_reason)`; `OAuthAuthorizationCode` / `OAuthAccessToken` / `OAuthRefreshToken` each gain `agent_id: str` and lose `connection_mode` / `connection_ids`.

- [ ] **Step 1: Write the failing schema test**

Create `tests/test_mcp_agents.py`:

```python
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from abm_server.database import Database
from abm_server.models import (
    AccountAuditEvent,
    ApiKey,
    McpAgent,
    OAuthAccessToken,
    OAuthRefreshToken,
    User,
    UserStatus,
    utcnow,
)


def test_mcp_agent_schema_roundtrip(database: Database) -> None:
    asyncio.run(database.create_schema())

    async def seed() -> tuple[str, str]:
        async with database.sessions() as session:
            user = User(
                email="owner@example.com",
                password_hash="hash",
                display_name="Owner",
                status=UserStatus.ACTIVE,
            )
            session.add(user)
            await session.flush()
            agent = McpAgent(
                user_id=user.id,
                client_id="client-1",
                name="Claude Code",
            )
            session.add(agent)
            await session.flush()
            session.add(
                OAuthRefreshToken(
                    token_hash="refresh-hash",
                    client_id="client-1",
                    user_id=user.id,
                    agent_id=agent.id,
                    scopes=["browser"],
                    expires_at=utcnow() + timedelta(hours=1),
                )
            )
            await session.commit()
            return user.id, agent.id

    async def verify() -> None:
        async with database.sessions() as session:
            agent = await session.scalar(select(McpAgent))
            assert agent is not None
            assert agent.connection_mode == "all"
            assert agent.connection_ids == []
            token = await session.scalar(select(OAuthRefreshToken))
            assert token is not None and token.agent_id == agent.id

    asyncio.run(seed())
    asyncio.run(verify())
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_mcp_agents.py::test_mcp_agent_schema_roundtrip -v`
Expected: FAIL with `ImportError: cannot import name 'McpAgent'`.

- [ ] **Step 3: Implement models**

Edit `abm_server/models/oauth.py`:

```python
class McpAgent(Base):
    __tablename__ = "mcp_agents"
    __table_args__ = (
        Index("ix_mcp_agents_user_revoked", "user_id", "revoked_at"),
        Index("ix_mcp_agents_user_client", "user_id", "client_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    connection_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    connection_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(32))
```

In `OAuthAuthorizationCode`, `OAuthAccessToken`, `OAuthRefreshToken`: delete lines `connection_mode` and `connection_ids`; add after `user_id`:

```python
    agent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mcp_agents.id", ondelete="CASCADE"), nullable=False
    )
```

Add `Index("ix_oauth_authorization_codes_agent_id", "agent_id")` to `OAuthAuthorizationCode.__table_args__`, and `Index("ix_oauth_access_tokens_agent_id", "agent_id")` / `Index("ix_oauth_refresh_tokens_agent_id", "agent_id")` to the token table args. Add `"McpAgent"` to `__all__`.

Edit `abm_server/models/__init__.py`: import `McpAgent` from `.oauth` and add `"McpAgent"` to `__all__`.

- [ ] **Step 4: Create migration**

Create `abm_server/migrations/versions/20261228_0020_mcp_agents.py`:

```python
"""Add MCP agents and move browser binding to agents.

Revision ID: 20261228_0020
Revises: 20261130_0019
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261228_0020"
down_revision: str | None = "20261130_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OAUTH_TABLES = (
    "oauth_authorization_codes",
    "oauth_access_tokens",
    "oauth_refresh_tokens",
)


def upgrade() -> None:
    bind = op.get_bind()
    for table in OAUTH_TABLES:
        bind.execute(sa.text(f"DELETE FROM {table}"))

    op.create_table(
        "mcp_agents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("connection_mode", sa.String(length=16), nullable=False, server_default="all"),
        sa.Column("connection_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mcp_agents_user_revoked", "mcp_agents", ["user_id", "revoked_at"])
    op.create_index("ix_mcp_agents_user_client", "mcp_agents", ["user_id", "client_id"])

    for table in OAUTH_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_column("connection_ids")
            batch.drop_column("connection_mode")
            batch.add_column(sa.Column("agent_id", sa.String(length=36), nullable=False))
            batch.create_foreign_key(
                f"fk_{table}_agent_id",
                "mcp_agents",
                ["agent_id"],
                ["id"],
                ondelete="CASCADE",
            )
            batch.create_index(f"ix_{table}_agent_id", ["agent_id"])


def downgrade() -> None:
    for table in OAUTH_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_agent_id")
            batch.drop_constraint(f"fk_{table}_agent_id", type_="foreignkey")
            batch.drop_column("agent_id")
            batch.add_column(
                sa.Column(
                    "connection_mode",
                    sa.String(length=16),
                    nullable=False,
                    server_default="auto",
                )
            )
            batch.add_column(
                sa.Column(
                    "connection_ids",
                    sa.JSON(),
                    nullable=False,
                    server_default=sa.text("'[]'"),
                )
            )
    op.drop_index("ix_mcp_agents_user_client", table_name="mcp_agents")
    op.drop_index("ix_mcp_agents_user_revoked", table_name="mcp_agents")
    op.drop_table("mcp_agents")
```

- [ ] **Step 5: Run test and verify migration applies**

Run: `python -m pytest tests/test_mcp_agents.py::test_mcp_agent_schema_roundtrip -v`
Expected: PASS.
Run against a temp SQLite DB:
```bash
ABM_DATABASE_URL=sqlite+aiosqlite:////tmp/abm-plan-mig.db python -m abm_server.migrate
```
Expected: exits 0; delete `/tmp/abm-plan-mig.db`.

- [ ] **Step 6: Commit**

```bash
git add abm_server/models/oauth.py abm_server/models/__init__.py abm_server/migrations/versions/20261228_0020_mcp_agents.py tests/test_mcp_agents.py
git commit -m "feat: add mcp_agents schema and migration"
```

---

### Task 2: Agent Domain Module

**Files:**
- Create: `abm_server/mcp/agents.py`
- Test: `tests/test_mcp_agents.py`

**Interfaces:**
- Consumes: `McpAgent`, `ApiKey`, `OAuthAccessToken`, `OAuthRefreshToken`, `OAuthAuthorizationCode`, `OAuthClient` models; `record_audit`.
- Produces:
  - `AGENT_CONNECTION_MODES = ("all", "selected")`
  - `list_agents(session, user_id) -> list[dict[str, Any]]`
  - `get_agent_detail(session, user_id, agent_id) -> dict[str, Any]`
  - `get_user_agent(session, user_id, agent_id) -> McpAgent`
  - `agent_status(session, agent, now=None) -> str` (`active|revoked|expired`)
  - `update_agent(session, *, user, agent_id, name=_UNSET, connection_mode=_UNSET, connection_ids=_UNSET) -> McpAgent`
  - `revoke_agent(session, *, user, agent_id, reason="user") -> McpAgent`
  - `delete_agent(session, *, user, agent_id) -> None`
  - `revoke_user_agents(session, *, user_id, except_agent_id=None, reason="account") -> list[str]`
  - `revoke_other_agents_for_client(session, *, user_id, client_id, keep_agent_id, reason="reauthorized") -> list[str]`
  - `remove_key_from_agents(session, *, user_id, key_id) -> int`

- [ ] **Step 1: Write failing domain tests**

Append to `tests/test_mcp_agents.py`:

```python
from abm_server.errors import ApiError
from abm_server.mcp.agents import (
    agent_status,
    delete_agent,
    list_agents,
    remove_key_from_agents,
    revoke_agent,
    update_agent,
)


async def _seed_owner(database: Database):
    async with database.sessions() as session:
        user = User(
            email="domain@example.com",
            password_hash="hash",
            display_name="Domain",
            status=UserStatus.ACTIVE,
        )
        session.add(user)
        await session.flush()
        active_key = ApiKey(
            user_id=user.id,
            name="Work",
            public_prefix="abm_work",
            key_hash="hash-work",
        )
        revoked_key = ApiKey(
            user_id=user.id,
            name="Old",
            public_prefix="abm_old",
            key_hash="hash-old",
            revoked_at=utcnow(),
        )
        session.add_all([active_key, revoked_key])
        await session.flush()
        agent = McpAgent(
            user_id=user.id,
            client_id="client-domain",
            name="Agent",
            connection_mode="all",
            connection_ids=[],
        )
        session.add(agent)
        await session.flush()
        session.add(
            OAuthRefreshToken(
                token_hash="domain-refresh",
                client_id="client-domain",
                user_id=user.id,
                agent_id=agent.id,
                scopes=["browser"],
                expires_at=utcnow() + timedelta(hours=1),
            )
        )
        await session.commit()
        return user.id, active_key.id, revoked_key.id, agent.id


async def test_update_agent_validates_binding_and_audits(database: Database) -> None:
    await database.create_schema()
    user_id, active_id, revoked_id, agent_id = await _seed_owner(database)
    async with database.sessions() as session:
        user = await session.get(User, user_id)
        assert user is not None
        agent = await update_agent(
            session,
            user=user,
            agent_id=agent_id,
            name="  Renamed  ",
            connection_mode="selected",
            connection_ids=[active_id, active_id],
        )
        await session.commit()
        assert agent.name == "Renamed"
        assert agent.connection_mode == "selected"
        assert agent.connection_ids == [active_id]

        with pytest.raises(ApiError) as invalid_key:
            await update_agent(
                session,
                user=user,
                agent_id=agent_id,
                connection_mode="selected",
                connection_ids=[revoked_id],
            )
        assert invalid_key.value.code == "ABM_VALIDATION_ERROR"

        with pytest.raises(ApiError) as all_with_ids:
            await update_agent(
                session,
                user=user,
                agent_id=agent_id,
                connection_mode="all",
                connection_ids=[active_id],
            )
        assert all_with_ids.value.code == "ABM_VALIDATION_ERROR"

        with pytest.raises(ApiError) as bad_mode:
            await update_agent(session, user=user, agent_id=agent_id, connection_mode="pinned")
        assert bad_mode.value.code == "ABM_VALIDATION_ERROR"

        cleared = await update_agent(session, user=user, agent_id=agent_id, connection_mode="all")
        await session.commit()
        assert cleared.connection_mode == "all"
        assert cleared.connection_ids == []

        events = (
            await session.scalars(
                select(AccountAuditEvent).where(
                    AccountAuditEvent.event_type == "ABM_MCP_AGENT_UPDATED"
                )
            )
        ).all()
        assert len(events) >= 2
        assert events[0].event_metadata["agentId"] == agent_id


async def test_revoke_delete_status_and_key_unlink(database: Database) -> None:
    await database.create_schema()
    user_id, active_id, _, agent_id = await _seed_owner(database)
    async with database.sessions() as session:
        user = await session.get(User, user_id)
        assert user is not None
        agent = await session.get(McpAgent, agent_id)
        assert agent is not None
        assert await agent_status(session, agent) == "active"
        assert await remove_key_from_agents(session, user_id=user_id, key_id=active_id) == 0

        await update_agent(session, user=user, agent_id=agent_id, connection_mode="selected", connection_ids=[active_id])
        assert await remove_key_from_agents(session, user_id=user_id, key_id=active_id) == 1
        await session.commit()
        await session.refresh(agent)
        assert agent.connection_mode == "selected"
        assert agent.connection_ids == []

        revoked = await revoke_agent(session, user=user, agent_id=agent_id)
        await session.commit()
        assert revoked.revoked_reason == "user"
        assert await agent_status(session, revoked) == "revoked"
        tokens = (await session.scalars(select(OAuthRefreshToken))).all()
        assert all(token.revoked_at is not None for token in tokens)

        deleted_tokens = tokens[0]
        await delete_agent(session, user=user, agent_id=agent_id)
        await session.commit()
        assert await session.get(McpAgent, agent_id) is None
        assert await session.get(OAuthRefreshToken, deleted_tokens.id) is None

        payloads = await list_agents(session, user_id)
        assert payloads == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_mcp_agents.py -k "update_agent or revoke_delete" -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'abm_server.mcp.agents'`.

- [ ] **Step 3: Implement `abm_server/mcp/agents.py`**

```python
"""MCP agent lifecycle: naming, browser binding, status and revocation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts import as_utc
from ..audit import record_audit
from ..errors import ApiError
from ..models import (
    ApiKey,
    McpAgent,
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthClient,
    OAuthRefreshToken,
    User,
    utcnow,
)

AGENT_CONNECTION_MODES = ("all", "selected")
AGENT_NAME_MAX_LENGTH = 120
_UNSET = object()


def _iso(value) -> str | None:
    moment = as_utc(value)
    return moment.isoformat() if moment is not None else None


async def has_valid_refresh_token(session: AsyncSession, agent_id: str, now=None) -> bool:
    moment = now or utcnow()
    row = await session.scalar(
        select(OAuthRefreshToken.id)
        .where(
            OAuthRefreshToken.agent_id == agent_id,
            OAuthRefreshToken.revoked_at.is_(None),
            OAuthRefreshToken.expires_at > moment,
        )
        .limit(1)
    )
    return row is not None


async def agent_status(session: AsyncSession, agent: McpAgent, now=None) -> str:
    if agent.revoked_at is not None:
        return "revoked"
    return "active" if await has_valid_refresh_token(session, agent.id, now) else "expired"


async def get_user_agent(session: AsyncSession, user_id: str, agent_id: str) -> McpAgent:
    agent = await session.get(McpAgent, agent_id)
    if agent is None or agent.user_id != user_id:
        raise ApiError(404, "ABM_AGENT_NOT_FOUND", "Agent not found.")
    return agent


def validate_agent_name(value: Any) -> str:
    if not isinstance(value, str):
        raise ApiError(400, "ABM_VALIDATION_ERROR", "name must be a string.")
    name = value.strip()
    if not name:
        raise ApiError(400, "ABM_VALIDATION_ERROR", "name must not be empty.")
    if len(name) > AGENT_NAME_MAX_LENGTH:
        raise ApiError(
            400,
            "ABM_VALIDATION_ERROR",
            f"name must not exceed {AGENT_NAME_MAX_LENGTH} characters.",
        )
    return name


async def _serialize_agents(
    session: AsyncSession,
    agents: list[McpAgent],
    *,
    now=None,
) -> list[dict[str, Any]]:
    moment = now or utcnow()
    if not agents:
        return []
    agent_ids = [agent.id for agent in agents]
    client_ids = sorted({agent.client_id for agent in agents})
    key_ids = sorted({kid for agent in agents for kid in (agent.connection_ids or [])})

    clients = {
        row.client_id: row.client_name
        for row in (
            await session.scalars(select(OAuthClient).where(OAuthClient.client_id.in_(client_ids)))
        ).all()
    }
    keys = (
        {
            row.id: row
            for row in (await session.scalars(select(ApiKey).where(ApiKey.id.in_(key_ids)))).all()
        }
        if key_ids
        else {}
    )
    valid_ids = set(
        (
            await session.scalars(
                select(OAuthRefreshToken.agent_id).where(
                    OAuthRefreshToken.agent_id.in_(agent_ids),
                    OAuthRefreshToken.revoked_at.is_(None),
                    OAuthRefreshToken.expires_at > moment,
                )
            )
        ).all()
    )
    payloads: list[dict[str, Any]] = []
    for agent in agents:
        if agent.revoked_at is not None:
            status = "revoked"
        elif agent.id in valid_ids:
            status = "active"
        else:
            status = "expired"
        payloads.append(
            {
                "id": agent.id,
                "name": agent.name,
                "clientId": agent.client_id,
                "clientName": clients.get(agent.client_id),
                "connectionMode": agent.connection_mode,
                "connectionIds": list(agent.connection_ids or []),
                "connectionKeys": [
                    {
                        "id": kid,
                        "name": keys[kid].name,
                        "prefix": keys[kid].public_prefix,
                        "status": "revoked" if keys[kid].revoked_at else "active",
                    }
                    for kid in (agent.connection_ids or [])
                    if kid in keys
                ],
                "status": status,
                "createdAt": _iso(agent.created_at),
                "updatedAt": _iso(agent.updated_at),
                "lastUsedAt": _iso(agent.last_used_at),
                "revokedAt": _iso(agent.revoked_at),
                "revokedReason": agent.revoked_reason,
            }
        )
    return payloads


async def list_agents(session: AsyncSession, user_id: str) -> list[dict[str, Any]]:
    agents = list(
        (
            await session.scalars(
                select(McpAgent)
                .where(McpAgent.user_id == user_id)
                .order_by(McpAgent.created_at.desc())
            )
        ).all()
    )
    return await _serialize_agents(session, agents)


async def get_agent_detail(session: AsyncSession, user_id: str, agent_id: str) -> dict[str, Any]:
    agent = await get_user_agent(session, user_id, agent_id)
    return (await _serialize_agents(session, [agent]))[0]


async def _revoke_tokens_for_agents(
    session: AsyncSession, agent_ids: list[str], now
) -> None:
    if not agent_ids:
        return
    for model in (OAuthAccessToken, OAuthRefreshToken):
        await session.execute(
            update(model)
            .where(model.agent_id.in_(agent_ids), model.revoked_at.is_(None))
            .values(revoked_at=now)
        )


async def update_agent(
    session: AsyncSession,
    *,
    user: User,
    agent_id: str,
    name: Any = _UNSET,
    connection_mode: Any = _UNSET,
    connection_ids: Any = _UNSET,
) -> McpAgent:
    agent = await get_user_agent(session, user.id, agent_id)
    if await agent_status(session, agent) != "active":
        raise ApiError(409, "ABM_AGENT_INACTIVE", "Only active agents can be edited.")

    new_mode = agent.connection_mode
    new_ids = list(agent.connection_ids or [])
    changed: list[str] = []

    if connection_mode is not _UNSET:
        if connection_mode not in AGENT_CONNECTION_MODES:
            raise ApiError(
                400, "ABM_VALIDATION_ERROR", "connectionMode must be all or selected."
            )
        new_mode = connection_mode
        changed.append("connectionMode")
        if new_mode == "all" and connection_ids is _UNSET:
            new_ids = []

    if connection_ids is not _UNSET:
        if not isinstance(connection_ids, list) or not all(
            isinstance(item, str) and item for item in connection_ids
        ):
            raise ApiError(
                400,
                "ABM_VALIDATION_ERROR",
                "connectionIds must be an array of non-empty strings.",
            )
        new_ids = list(dict.fromkeys(connection_ids))
        changed.append("connectionIds")

    if new_mode == "all":
        if new_ids:
            raise ApiError(
                400,
                "ABM_VALIDATION_ERROR",
                "connectionIds must be empty when connectionMode is all.",
            )
        new_ids = []
    elif new_ids:
        allowed = set(
            (
                await session.scalars(
                    select(ApiKey.id).where(
                        ApiKey.user_id == user.id,
                        ApiKey.revoked_at.is_(None),
                        ApiKey.id.in_(new_ids),
                    )
                )
            ).all()
        )
        if allowed != set(new_ids):
            raise ApiError(
                400,
                "ABM_VALIDATION_ERROR",
                "A selected connection does not exist or is revoked.",
            )

    if name is not _UNSET:
        new_name = validate_agent_name(name)
        if new_name != agent.name:
            agent.name = new_name
            changed.append("name")

    if new_mode != agent.connection_mode:
        agent.connection_mode = new_mode
    if new_ids != list(agent.connection_ids or []):
        agent.connection_ids = new_ids
    agent.updated_at = utcnow()
    if changed:
        record_audit(
            session,
            event_type="ABM_MCP_AGENT_UPDATED",
            actor_user_id=user.id,
            subject_user_id=user.id,
            metadata={"agentId": agent.id, "changed": changed},
        )
    return agent


async def revoke_agent(
    session: AsyncSession,
    *,
    user: User,
    agent_id: str,
    reason: str = "user",
) -> McpAgent:
    agent = await get_user_agent(session, user.id, agent_id)
    if agent.revoked_at is None:
        now = utcnow()
        agent.revoked_at = now
        agent.revoked_reason = reason
        agent.updated_at = now
        await _revoke_tokens_for_agents(session, [agent.id], now)
        record_audit(
            session,
            event_type="ABM_MCP_AGENT_REVOKED",
            actor_user_id=user.id,
            subject_user_id=user.id,
            metadata={"agentId": agent.id, "reason": reason},
        )
    return agent


async def delete_agent(session: AsyncSession, *, user: User, agent_id: str) -> None:
    agent = await get_user_agent(session, user.id, agent_id)
    if await agent_status(session, agent) == "active":
        raise ApiError(409, "ABM_AGENT_ACTIVE", "Revoke the agent before deleting it.")
    for model in (OAuthAccessToken, OAuthRefreshToken, OAuthAuthorizationCode):
        await session.execute(delete(model).where(model.agent_id == agent.id))
    record_audit(
        session,
        event_type="ABM_MCP_AGENT_DELETED",
        actor_user_id=user.id,
        subject_user_id=user.id,
        metadata={"agentId": agent.id},
    )
    await session.delete(agent)


async def revoke_user_agents(
    session: AsyncSession,
    *,
    user_id: str,
    except_agent_id: str | None = None,
    reason: str = "account",
) -> list[str]:
    query = select(McpAgent).where(
        McpAgent.user_id == user_id,
        McpAgent.revoked_at.is_(None),
    )
    if except_agent_id is not None:
        query = query.where(McpAgent.id != except_agent_id)
    agents = list((await session.scalars(query)).all())
    now = utcnow()
    ids = [agent.id for agent in agents]
    for agent in agents:
        agent.revoked_at = now
        agent.revoked_reason = reason
        agent.updated_at = now
    await _revoke_tokens_for_agents(session, ids, now)
    return ids


async def revoke_other_agents_for_client(
    session: AsyncSession,
    *,
    user_id: str,
    client_id: str,
    keep_agent_id: str,
    reason: str = "reauthorized",
) -> list[str]:
    query = select(McpAgent).where(
        McpAgent.user_id == user_id,
        McpAgent.client_id == client_id,
        McpAgent.id != keep_agent_id,
        McpAgent.revoked_at.is_(None),
    )
    agents = list((await session.scalars(query)).all())
    now = utcnow()
    ids = [agent.id for agent in agents]
    for agent in agents:
        agent.revoked_at = now
        agent.revoked_reason = reason
        agent.updated_at = now
    await _revoke_tokens_for_agents(session, ids, now)
    return ids


async def remove_key_from_agents(session: AsyncSession, *, user_id: str, key_id: str) -> int:
    agents = list(
        (
            await session.scalars(
                select(McpAgent).where(
                    McpAgent.user_id == user_id,
                    McpAgent.connection_mode == "selected",
                )
            )
        ).all()
    )
    changed = 0
    now = utcnow()
    for agent in agents:
        ids = list(agent.connection_ids or [])
        if key_id in ids:
            agent.connection_ids = [item for item in ids if item != key_id]
            agent.updated_at = now
            changed += 1
    return changed
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_agents.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add abm_server/mcp/agents.py tests/test_mcp_agents.py
git commit -m "feat: add MCP agent domain module"
```

---

### Task 3: Console REST API and API Key Unlink

**Files:**
- Create: `abm_server/api/routes/mcp_agents.py`
- Modify: `abm_server/api/__init__.py`
- Modify: `abm_server/api/routes/api_keys.py`
- Modify: `abm_server/mcp/service.py` (`_api_key_revoke` only)
- Test: `tests/test_mcp_agents.py`

**Interfaces:**
- Consumes: Task 2 functions.
- Produces endpoints:
  - `GET /api/v1/mcp-agents` → list payload
  - `PATCH /api/v1/mcp-agents/{agent_id}` → updated payload
  - `POST /api/v1/mcp-agents/{agent_id}/revoke` → revoked payload
  - `DELETE /api/v1/mcp-agents/{agent_id}` → 204

- [ ] **Step 1: Write failing API tests**

Append to `tests/test_mcp_agents.py`:

```python
from fastapi.testclient import TestClient

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-password-123"


def _login_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {
        "X-CSRF-Token": response.json()["csrfToken"],
        "Origin": "http://testserver",
    }


async def _admin_id(database: Database) -> str:
    async with database.sessions() as session:
        user = await session.scalar(select(User).where(User.email == ADMIN_EMAIL))
        assert user is not None
        return user.id


async def _seed_api_agent(
    database: Database,
    *,
    user_id: str,
    client_id: str = "console-client",
    name: str = "Console Agent",
    mode: str = "all",
    ids: list[str] | None = None,
    revoked: bool = False,
    valid_refresh: bool = True,
) -> str:
    async with database.sessions() as session:
        agent = McpAgent(
            user_id=user_id,
            client_id=client_id,
            name=name,
            connection_mode=mode,
            connection_ids=list(ids or []),
            revoked_at=utcnow() if revoked else None,
            revoked_reason="user" if revoked else None,
        )
        session.add(agent)
        await session.flush()
        if valid_refresh and not revoked:
            session.add(
                OAuthRefreshToken(
                    token_hash=f"refresh-{agent.id}",
                    client_id=client_id,
                    user_id=user_id,
                    agent_id=agent.id,
                    scopes=["browser"],
                    expires_at=utcnow() + timedelta(hours=1),
                )
            )
        await session.commit()
        return agent.id


def test_agents_api_crud_and_validation(
    admin_client: TestClient,
    admin_database: Database,
) -> None:
    headers = _login_headers(admin_client)
    user_id = asyncio.run(_admin_id(admin_database))

    active = admin_client.post("/api/v1/api-keys", json={"name": "Runtime A"}, headers=headers)
    other = admin_client.post("/api/v1/api-keys", json={"name": "Runtime B"}, headers=headers)
    assert active.status_code == 201 and other.status_code == 201
    active_id = active.json()["id"]
    other_id = other.json()["id"]
    agent_id = asyncio.run(
        _seed_api_agent(admin_database, user_id=user_id, client_id="console-client")
    )

    async def seed_foreign() -> tuple[str, str]:
        async with admin_database.sessions() as session:
            foreign = User(
                email="foreign@example.com",
                password_hash="hash",
                display_name="Foreign",
                status=UserStatus.ACTIVE,
            )
            session.add(foreign)
            await session.flush()
            foreign_key = ApiKey(
                user_id=foreign.id,
                name="Foreign Key",
                public_prefix="abm_foreign",
                key_hash="hash-foreign",
            )
            session.add(foreign_key)
            await session.flush()
            foreign_agent = McpAgent(
                user_id=foreign.id,
                client_id="foreign-client",
                name="Foreign Agent",
            )
            session.add(foreign_agent)
            await session.commit()
            return foreign_key.id, foreign_agent.id

    foreign_key_id, foreign_agent_id = asyncio.run(seed_foreign())

    listed = admin_client.get("/api/v1/mcp-agents")
    assert listed.status_code == 200
    items = listed.json()
    assert [item["id"] for item in items] == [agent_id]
    assert items[0]["connectionMode"] == "all"
    assert items[0]["status"] == "active"

    patched = admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={
            "name": "Renamed",
            "connectionMode": "selected",
            "connectionIds": [active_id, active_id],
        },
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "Renamed"
    assert patched.json()["connectionMode"] == "selected"
    assert patched.json()["connectionIds"] == [active_id]
    assert patched.json()["connectionKeys"][0]["id"] == active_id

    for payload in (
        {"connectionMode": "all", "connectionIds": [active_id]},
        {"connectionMode": "pinned"},
        {"connectionMode": "selected", "connectionIds": [foreign_key_id]},
        {"name": "   "},
        {"name": "x" * 121},
        {"connectionIds": "not-a-list"},
    ):
        response = admin_client.patch(
            f"/api/v1/mcp-agents/{agent_id}", json=payload, headers=headers
        )
        assert response.status_code == 400, (payload, response.text)
        assert response.json()["error"]["code"] == "ABM_VALIDATION_ERROR"

    foreign_patch = admin_client.patch(
        f"/api/v1/mcp-agents/{foreign_agent_id}",
        json={"name": "Hijacked"},
        headers=headers,
    )
    assert foreign_patch.status_code == 404

    csrf_missing = admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"name": "No CSRF"},
        headers={"Origin": "http://testserver"},
    )
    assert csrf_missing.status_code == 403

    active_delete = admin_client.delete(f"/api/v1/mcp-agents/{agent_id}", headers=headers)
    assert active_delete.status_code == 409
    assert active_delete.json()["error"]["code"] == "ABM_AGENT_ACTIVE"

    revoked = admin_client.post(f"/api/v1/mcp-agents/{agent_id}/revoke", headers=headers)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"
    assert revoked.json()["revokedReason"] == "user"

    inactive_patch = admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}", json={"name": "Too late"}, headers=headers
    )
    assert inactive_patch.status_code == 409
    assert inactive_patch.json()["error"]["code"] == "ABM_AGENT_INACTIVE"

    deleted = admin_client.delete(f"/api/v1/mcp-agents/{agent_id}", headers=headers)
    assert deleted.status_code == 204
    assert admin_client.get("/api/v1/mcp-agents").json() == []

    expired_id = asyncio.run(
        _seed_api_agent(
            admin_database,
            user_id=user_id,
            client_id="expired-client",
            name="Expired",
            valid_refresh=False,
        )
    )
    expired = admin_client.get("/api/v1/mcp-agents").json()
    assert expired[0]["id"] == expired_id and expired[0]["status"] == "expired"
    expired_patch = admin_client.patch(
        f"/api/v1/mcp-agents/{expired_id}", json={"name": "Nope"}, headers=headers
    )
    assert expired_patch.status_code == 409
    assert expired_patch.json()["error"]["code"] == "ABM_AGENT_INACTIVE"
    expired_delete = admin_client.delete(f"/api/v1/mcp-agents/{expired_id}", headers=headers)
    assert expired_delete.status_code == 204

    bad_json = admin_client.patch(
        f"/api/v1/mcp-agents/{foreign_agent_id}",
        content="not-json",
        headers={**headers, "Content-Type": "application/json"},
    )
    assert bad_json.status_code == 400


def test_revoking_api_key_unlinks_agents(
    admin_client: TestClient,
    admin_database: Database,
) -> None:
    headers = _login_headers(admin_client)
    user_id = asyncio.run(_admin_id(admin_database))
    key = admin_client.post("/api/v1/api-keys", json={"name": "Bound"}, headers=headers)
    assert key.status_code == 201
    key_id = key.json()["id"]
    agent_id = asyncio.run(
        _seed_api_agent(
            admin_database,
            user_id=user_id,
            client_id="unlink-client",
            mode="selected",
            ids=[key_id],
        )
    )
    revoked = admin_client.delete(f"/api/v1/api-keys/{key_id}", headers=headers)
    assert revoked.status_code == 204

    async def binding() -> tuple[str, list[str]]:
        async with admin_database.sessions() as session:
            agent = await session.get(McpAgent, agent_id)
            assert agent is not None
            return agent.connection_mode, list(agent.connection_ids)

    assert asyncio.run(binding()) == ("selected", [])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_mcp_agents.py -k "agents_api_crud or revoking_api_key" -v`
Expected: FAIL with 404 on `/api/v1/mcp-agents`.

- [ ] **Step 3: Implement route and wire key revocation**

Create `abm_server/api/routes/mcp_agents.py`:

```python
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ...auth.dependencies import AuthContext, get_current_auth, require_csrf
from ...database import get_session
from ...errors import ApiError
from ...mcp.agents import (
    delete_agent,
    get_agent_detail,
    list_agents,
    revoke_agent,
    update_agent,
)

router = APIRouter(prefix="/api/v1/mcp-agents", tags=["mcp-agents"])


@router.get("")
async def list_mcp_agents(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_session),
) -> list[dict]:
    return await list_agents(db, auth.user.id)


@router.patch("/{agent_id}")
async def patch_mcp_agent(
    agent_id: str,
    request: Request,
    auth: AuthContext = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> dict:
    try:
        body = await request.json()
    except Exception as exc:
        raise ApiError(400, "ABM_VALIDATION_ERROR", "Request body must be JSON.") from exc
    if not isinstance(body, dict):
        raise ApiError(400, "ABM_VALIDATION_ERROR", "Request body must be a JSON object.")
    kwargs: dict = {}
    if "name" in body:
        kwargs["name"] = body["name"]
    if "connectionMode" in body:
        kwargs["connection_mode"] = body["connectionMode"]
    if "connectionIds" in body:
        kwargs["connection_ids"] = body["connectionIds"]
    if not kwargs:
        raise ApiError(400, "ABM_VALIDATION_ERROR", "No fields to update.")
    await update_agent(db, user=auth.user, agent_id=agent_id, **kwargs)
    await db.commit()
    return await get_agent_detail(db, auth.user.id, agent_id)


@router.post("/{agent_id}/revoke")
async def revoke_mcp_agent(
    agent_id: str,
    auth: AuthContext = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> dict:
    await revoke_agent(db, user=auth.user, agent_id=agent_id)
    await db.commit()
    return await get_agent_detail(db, auth.user.id, agent_id)


@router.delete("/{agent_id}", status_code=204)
async def delete_mcp_agent(
    agent_id: str,
    auth: AuthContext = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> Response:
    await delete_agent(db, user=auth.user, agent_id=agent_id)
    await db.commit()
    return Response(status_code=204)
```

Edit `abm_server/api/__init__.py`: import `mcp_agents` and `api_router.include_router(mcp_agents.router)`.

Edit `abm_server/api/routes/api_keys.py`: import `remove_key_from_agents` from `...mcp.agents`; inside `delete_key` after `key = await revoke_api_key(...)` add:

```python
        await remove_key_from_agents(db, user_id=auth.user.id, key_id=key.id)
```

Edit `abm_server/mcp/service.py` imports: add `from .agents import remove_key_from_agents`; in `_api_key_revoke`, inside the session block after `key = await revoke_api_key(db, user=user, key_id=key_id)` add:

```python
            await remove_key_from_agents(db, user_id=user.id, key_id=key.id)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_agents.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add abm_server/api/routes/mcp_agents.py abm_server/api/__init__.py abm_server/api/routes/api_keys.py abm_server/mcp/service.py tests/test_mcp_agents.py
git commit -m "feat: add MCP agent console API and key unlink"
```

---

### Task 4: OAuth Authorization and Token Flow

**Files:**
- Modify: `abm_server/mcp/oauth.py`
- Modify: `abm_server/web/routes.py` (`oauth_authorize_decision` only; GET page cleanup is Task 8)
- Test: `tests/test_oauth_agent_binding.py`

**Interfaces:**
- Consumes: Task 2 `revoke_user_agents`, `revoke_other_agents_for_client`; Task 1 `McpAgent`.
- Produces:
  - `approve_authorization(self, request_id, *, user, session=None) -> str` creates an `all` Agent and links it to the auth code.
  - `issue_tokens(session, *, client_id, user_id, scopes, resource, agent_id) -> OAuthToken`.
  - `revoke_user_tokens(self, session, *, user_id, except_agent_id=None, reason="account") -> None`.
  - `OAuthService.agent_locks` (`KeyedLockPool`).
  - Access token claims: `user_id`, `token_id`, `agent_id`, `connection_mode`, `connection_ids` (live from Agent).
  - `OAuthService.last_used_touch_seconds = 60` behavior in `load_access_token`.

- [ ] **Step 1: Write failing OAuth flow tests**

Create `tests/test_oauth_agent_binding.py`:

```python
from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketState

from abm_server.extension_gateway import GatewayPeer
from abm_server.models import (
    McpAgent,
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthRefreshToken,
    utcnow,
)

MCP_ACCEPT = "application/json, text/event-stream"
SCOPES = "browser account:read account:write"
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-password-123"


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


def login_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {
        "X-CSRF-Token": response.json()["csrfToken"],
        "Origin": "http://testserver",
    }


def register_client(client: TestClient, *, name: str = "Test Agent") -> str:
    response = client.post(
        "/register",
        json={
            "client_name": name,
            "redirect_uris": ["http://127.0.0.1:9999/callback"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": SCOPES,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["client_id"]


def start_authorization(client: TestClient, *, client_id: str, challenge: str) -> str:
    response = client.get(
        "/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:9999/callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "state-1",
            "scope": SCOPES,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    return parse_qs(urlsplit(location).query)["request_id"][0]


def approve(
    client: TestClient,
    *,
    request_id: str,
    headers: dict[str, str],
    extra: dict | None = None,
) -> str:
    page = client.get(f"/oauth/authorize?request_id={request_id}")
    assert page.status_code == 200, page.text
    body = {"requestId": request_id, "decision": "approve", **(extra or {})}
    response = client.post("/oauth/authorize", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return parse_qs(urlsplit(response.json()["redirect"]).query)["code"][0]


def exchange_code(client: TestClient, *, client_id: str, code: str, verifier: str) -> dict:
    response = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://127.0.0.1:9999/callback",
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def authorize_agent(
    client: TestClient,
    headers: dict[str, str],
    *,
    client_name: str = "Test Agent",
    extra: dict | None = None,
) -> dict:
    client_id = register_client(client, name=client_name)
    verifier, challenge = pkce_pair()
    request_id = start_authorization(client, client_id=client_id, challenge=challenge)
    code = approve(client, request_id=request_id, headers=headers, extra=extra)
    tokens = exchange_code(client, client_id=client_id, code=code, verifier=verifier)
    return {"client_id": client_id, "tokens": tokens}


def mcp_session(client: TestClient, *, headers: dict[str, str]) -> dict[str, str]:
    request_headers = {"Accept": MCP_ACCEPT, **headers}
    response = client.post(
        "/mcp",
        headers=request_headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        },
    )
    assert response.status_code == 200, response.text
    session_id = response.headers["mcp-session-id"]
    protocol_version = response.json()["result"]["protocolVersion"]
    session_headers = {
        **request_headers,
        "mcp-session-id": session_id,
        "mcp-protocol-version": protocol_version,
    }
    initialized = client.post(
        "/mcp",
        headers=session_headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert initialized.status_code == 200, initialized.text
    return session_headers


def mcp_rpc(
    client: TestClient,
    *,
    headers: dict[str, str],
    method: str,
    params: dict | None = None,
    request_id: int = 2,
) -> dict:
    payload: dict = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    response = client.post("/mcp", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert "error" not in data, data
    return data["result"]


def tool_call(
    client: TestClient,
    headers: dict[str, str],
    name: str,
    arguments: dict | None = None,
    request_id: int = 2,
) -> dict:
    return mcp_rpc(
        client,
        headers=headers,
        method="tools/call",
        params={"name": name, "arguments": arguments or {}},
        request_id=request_id,
    )


def test_authorization_creates_agent_and_tokens_reference_it(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    verifier, challenge = pkce_pair()
    client_id = register_client(admin_client, name="Claude Code")
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    code = approve(
        admin_client,
        request_id=request_id,
        headers=headers,
        extra={"connectionMode": "pinned", "connectionIds": ["ignored"]},
    )

    async def code_agent() -> McpAgent:
        async with admin_database.sessions() as session:
            row = await session.scalar(
                select(OAuthAuthorizationCode).where(
                    OAuthAuthorizationCode.agent_id.is_not(None)
                )
            )
            assert row is not None
            agent = await session.get(McpAgent, row.agent_id)
            assert agent is not None
            assert agent.connection_mode == "all"
            assert agent.connection_ids == []
            assert agent.name == "Claude Code"
            return agent

    agent = asyncio.run(code_agent())
    tokens = exchange_code(admin_client, client_id=client_id, code=code, verifier=verifier)

    async def token_agents() -> tuple[str, str]:
        async with admin_database.sessions() as session:
            access = await session.scalar(
                select(OAuthAccessToken).where(OAuthAccessToken.agent_id == agent.id)
            )
            refresh = await session.scalar(
                select(OAuthRefreshToken).where(OAuthRefreshToken.agent_id == agent.id)
            )
            assert access is not None and refresh is not None
            return access.agent_id, refresh.agent_id

    assert asyncio.run(token_agents()) == (agent.id, agent.id)
    assert tokens["access_token"]


def test_reauthorization_replaces_same_client_agents_only(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    client_id = register_client(admin_client, name="Same Client")
    verifier, challenge = pkce_pair()
    first_request = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    first_code = approve(admin_client, request_id=first_request, headers=headers)
    first_tokens = exchange_code(
        admin_client, client_id=client_id, code=first_code, verifier=verifier
    )

    other = authorize_agent(admin_client, headers, client_name="Other Client")

    verifier2, challenge2 = pkce_pair()
    second_request = start_authorization(admin_client, client_id=client_id, challenge=challenge2)
    second_code = approve(admin_client, request_id=second_request, headers=headers)
    second_tokens = exchange_code(
        admin_client, client_id=client_id, code=second_code, verifier=verifier2
    )

    async def agents() -> list[McpAgent]:
        async with admin_database.sessions() as session:
            rows = await session.scalars(
                select(McpAgent).where(McpAgent.client_id == client_id).order_by(McpAgent.created_at)
            )
            return list(rows.all())

    agents_list = asyncio.run(agents())
    assert len(agents_list) == 2
    assert agents_list[0].revoked_at is not None
    assert agents_list[0].revoked_reason == "reauthorized"
    assert agents_list[1].revoked_at is None

    async def token_revoked(raw_token: str) -> bool:
        from abm_server.auth.security import digest_token

        async with admin_database.sessions() as session:
            row = await session.scalar(
                select(OAuthAccessToken).where(
                    OAuthAccessToken.token_hash == digest_token(raw_token)
                )
            )
            assert row is not None
            return row.revoked_at is not None

    assert asyncio.run(token_revoked(first_tokens["access_token"])) is True
    assert asyncio.run(token_revoked(second_tokens["access_token"])) is False
    assert other["tokens"]["access_token"]


def test_revoked_agent_invalidates_access_and_refresh(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    created = authorize_agent(admin_client, headers, client_name="Revocable")
    client_id = created["client_id"]
    tokens = created["tokens"]

    async def revoke() -> None:
        async with admin_database.sessions() as session:
            agent = await session.scalar(select(McpAgent))
            assert agent is not None
            agent.revoked_at = utcnow()
            agent.revoked_reason = "user"
            await session.commit()

    asyncio.run(revoke())

    provider = admin_client.app.state.oauth_service.provider
    assert asyncio.run(provider.load_access_token(tokens["access_token"])) is None
    refresh = admin_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert refresh.status_code == 400
    assert refresh.json()["error"] == "invalid_grant"


def test_access_claims_use_live_agent_binding(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    created = authorize_agent(admin_client, headers, client_name="Live Binding")
    token = created["tokens"]["access_token"]

    async def switch_binding() -> None:
        async with admin_database.sessions() as session:
            agent = await session.scalar(select(McpAgent))
            assert agent is not None
            agent.connection_mode = "selected"
            agent.connection_ids = ["key-x"]
            await session.commit()

    asyncio.run(switch_binding())
    access = asyncio.run(
        admin_client.app.state.oauth_service.provider.load_access_token(token)
    )
    assert access is not None
    assert access.claims["connection_mode"] == "selected"
    assert access.claims["connection_ids"] == ["key-x"]
    assert access.claims["agent_id"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_oauth_agent_binding.py -v`
Expected: FAIL (`OAuthAuthorizationCode` has no `agent_id` / approval rejects pinned key).

- [ ] **Step 3: Implement OAuth changes in `abm_server/mcp/oauth.py`**

Imports: add `update` from sqlalchemy, `SQLAlchemyError` from sqlalchemy.exc, `KeyedLockPool` from `..concurrency`, `McpAgent` from `..models`, and helpers from `.agents`:

```python
from .agents import revoke_other_agents_for_client, revoke_user_agents
```

`OAuthProvider.exchange_authorization_code` replace the token-issuing block:

```python
            row.used_at = utcnow()
            async with self.service.agent_locks.hold(row.user_id):
                await revoke_other_agents_for_client(
                    session,
                    user_id=row.user_id,
                    client_id=row.client_id,
                    keep_agent_id=row.agent_id,
                    reason="reauthorized",
                )
                tokens = await self.service.issue_tokens(
                    session,
                    client_id=row.client_id,
                    user_id=row.user_id,
                    scopes=list(row.scopes),
                    resource=row.resource,
                    agent_id=row.agent_id,
                )
            await session.commit()
            return tokens
```

`load_refresh_token` after row checks:

```python
            agent = await session.get(McpAgent, row.agent_id)
            if agent is None or agent.revoked_at is not None:
                return None
```

`exchange_refresh_token`: pass `agent_id=row.agent_id` to `issue_tokens` (remove connection args).

`load_access_token` replace claims construction:

```python
            agent = await session.get(McpAgent, row.agent_id)
            if agent is None or agent.revoked_at is not None:
                return None
            now = utcnow()
            last_used = as_utc(agent.last_used_at)
            if last_used is None or (now - last_used) >= timedelta(seconds=60):
                agent.last_used_at = now
                try:
                    await session.commit()
                except SQLAlchemyError:
                    await session.rollback()
            return AccessToken(
                token=token,
                client_id=row.client_id,
                scopes=list(row.scopes),
                expires_at=int(_timestamp(row.expires_at)),
                resource=row.resource,
                subject=row.user_id,
                claims={
                    "user_id": row.user_id,
                    "token_id": row.id,
                    "agent_id": agent.id,
                    "connection_mode": agent.connection_mode,
                    "connection_ids": list(agent.connection_ids or []),
                },
            )
```

`OAuthService.__init__`: add `self.agent_locks = KeyedLockPool()`.

`issue_tokens` signature and body: remove `connection_mode` / `connection_ids` params; add `agent_id: str`; validate:

```python
        agent = await session.get(McpAgent, agent_id)
        if agent is None or agent.revoked_at is not None or agent.user_id != user_id:
            raise TokenError("invalid_grant", "The authorization is no longer active.")
```

and store `agent_id=agent_id` on both token rows.

`approve_authorization`: signature `async def approve_authorization(self, request_id: str, *, user: User, session: AsyncSession | None = None) -> str:`; delete connection validation. After pending row validation add:

```python
            client = await db.get(OAuthClient, row.client_id)
            default_name = (client.client_name if client and client.client_name else "") or "MCP Agent"
            default_name = default_name.strip()[:120] or "MCP Agent"
            agent = McpAgent(
                user_id=user.id,
                client_id=row.client_id,
                name=default_name,
                connection_mode="all",
                connection_ids=[],
            )
            db.add(agent)
            await db.flush()
```

Use `agent_id=agent.id` in `OAuthAuthorizationCode` and remove connection fields; audit metadata:

```python
                metadata={
                    "clientId": row.client_id,
                    "agentId": agent.id,
                    "scopes": list(row.scopes),
                },
```

`revoke_user_tokens` replace with:

```python
    async def revoke_user_tokens(
        self,
        session: AsyncSession,
        *,
        user_id: str,
        except_agent_id: str | None = None,
        reason: str = "account",
    ) -> None:
        now = utcnow()
        await revoke_user_agents(
            session,
            user_id=user_id,
            except_agent_id=except_agent_id,
            reason=reason,
        )
        for model in (OAuthAccessToken, OAuthRefreshToken):
            statement = update(model).where(
                model.user_id == user_id,
                model.revoked_at.is_(None),
            )
            if except_agent_id is not None:
                statement = statement.where(model.agent_id != except_agent_id)
            await session.execute(statement.values(revoked_at=now))
```

Edit `abm_server/web/routes.py` `oauth_authorize_decision`: delete the `connection_mode` / `connection_ids` parsing and validation blocks and call:

```python
    oauth = request.app.state.oauth_service
    if decision == "approve":
        redirect = await oauth.approve_authorization(
            request_id,
            user=auth.user,
            session=db,
        )
    else:
        redirect = await oauth.deny_authorization(request_id, session=db)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_oauth_agent_binding.py tests/test_mcp_agents.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add abm_server/mcp/oauth.py abm_server/web/routes.py tests/test_oauth_agent_binding.py
git commit -m "feat: create MCP agents during OAuth and resolve binding from agent"
```

---

### Task 5: Runtime Live Binding Policy

**Files:**
- Modify: `abm_server/auth/dependencies.py` (`RuntimeAuth`)
- Modify: `abm_server/mcp/service.py` (`McpAuthMiddleware`, `_call_browser_tool`, `_connection_policy`, `_open_browser_session`, `_gateway_connection_id`)
- Test: `tests/test_oauth_agent_binding.py`

**Interfaces:**
- Consumes: Task 4 claims `agent_id` / live `connection_mode` / `connection_ids`; Task 3 PATCH endpoint.
- Produces: `RuntimeAuth.agent_id`; `McpService._connection_policy(auth) -> set[str] | None`; `ABM_CONNECTION_FORBIDDEN` action `open_account_portal`.

- [ ] **Step 1: Write failing runtime tests**

Append to `tests/test_oauth_agent_binding.py`:

```python
from abm_server.auth.security import digest_token


class _FakeWebSocket:
    client_state = WebSocketState.CONNECTED

    async def send_json(self, _message: dict) -> None:
        return None

    async def close(self, code: int = 1000, reason: str = "") -> None:
        return None


def _agent_id_for(client: TestClient, client_id: str) -> str:
    agents = client.get("/api/v1/mcp-agents").json()
    matches = [item for item in agents if item["clientId"] == client_id]
    assert matches
    return matches[0]["id"]


def test_live_rebinding_narrows_and_widens_runtime_access(
    admin_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = login_headers(admin_client)
    key_a = admin_client.post("/api/v1/api-keys", json={"name": "A"}, headers=headers).json()
    key_b = admin_client.post("/api/v1/api-keys", json={"name": "B"}, headers=headers).json()

    # Register peers synchronously through the TestClient portal.
    status = admin_client.get(
        "/api/v1/session/status",
        headers={"Authorization": f"Bearer {key_a['plaintext']}"},
    )
    user_id = status.json()["account"]["id"]
    gateway = admin_client.app.state.extension_gateway
    for index, item in enumerate([key_a, key_b]):
        peer = GatewayPeer(
            websocket=_FakeWebSocket(),  # type: ignore[arg-type]
            api_key_id=item["id"],
            user_id=user_id,
            extension_id=f"extension-{index}",
            extension_version="3.0.0",
            connected_at=datetime.now(UTC),
            last_seen=datetime.now(UTC),
        )
        admin_client.portal.call(gateway.register, peer)
    calls: list[str] = []

    async def fake_call_tool(
        *,
        connection_id: str | None = None,
        api_key_id: str | None = None,
        name: str,
        arguments: dict,
        context: dict | None = None,
        timeout_ms: int | None = None,
    ) -> dict:
        del name, arguments, context, timeout_ms
        selected = connection_id or api_key_id or ""
        calls.append(selected)
        return {"content": [{"type": "text", "text": selected}]}

    monkeypatch.setattr(gateway, "call_tool", fake_call_tool)

    created = authorize_agent(admin_client, headers, client_name="Rebind Agent")
    client_id = created["client_id"]
    agent_id = _agent_id_for(admin_client, client_id)
    oauth_headers = {"Authorization": f"Bearer {created['tokens']['access_token']}"}
    session_headers = mcp_session(admin_client, headers=oauth_headers)

    first = tool_call(
        admin_client, session_headers, "browser_navigate", {"url": "https://example.com"}
    )
    assert first["isError"] is False
    first_selected = first["content"][0]["text"]
    assert first_selected in {key_a["id"], key_b["id"]}

    narrowed = admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "selected", "connectionIds": [key_b["id"]]},
        headers=headers,
    )
    assert narrowed.status_code == 200

    second = tool_call(
        admin_client, session_headers, "browser_navigate", {"url": "https://example.com"}
    )
    assert second["isError"] is False
    assert calls[-1] == key_b["id"]

    opened = tool_call(
        admin_client, session_headers, "browser_open_session", {}, request_id=10
    )
    assert opened["isError"] is False
    session_id = opened["structuredContent"]["browserSessionId"]
    assert opened["structuredContent"]["connectionId"] == key_b["id"]

    admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "selected", "connectionIds": [key_a["id"]]},
        headers=headers,
    )
    forbidden = tool_call(
        admin_client,
        session_headers,
        "browser_navigate",
        {"url": "https://example.com", "browserSessionId": session_id},
        request_id=11,
    )
    assert forbidden["isError"] is True
    assert forbidden["structuredContent"]["error"]["code"] == "ABM_CONNECTION_FORBIDDEN"
    assert forbidden["structuredContent"]["error"]["action"] == "open_account_portal"

    reopened = tool_call(
        admin_client, session_headers, "browser_open_session", {}, request_id=12
    )
    assert reopened["isError"] is False
    assert reopened["structuredContent"]["connectionId"] == key_a["id"]

    admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "selected", "connectionIds": []},
        headers=headers,
    )
    none_left = tool_call(
        admin_client, session_headers, "browser_open_session", {}, request_id=13
    )
    assert none_left["isError"] is True
    assert none_left["structuredContent"]["error"]["code"] == "ABM_EXTENSION_OFFLINE"

    admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "all"},
        headers=headers,
    )
    restored = tool_call(
        admin_client, session_headers, "browser_open_session", {}, request_id=14
    )
    assert restored["isError"] is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_oauth_agent_binding.py::test_live_rebinding_narrows_and_widens_runtime_access -v`
Expected: FAIL (binding still read from claims frozen at token issuance / `pinned` handling).

- [ ] **Step 3: Implement runtime policy**

`abm_server/auth/dependencies.py`, `RuntimeAuth`:

```python
    access_token_id: str | None = None
    agent_id: str | None = None
    connection_mode: str = "all"
    connection_ids: tuple[str, ...] = ()
```

`abm_server/mcp/service.py` `McpAuthMiddleware`: pass `agent_id=claims.get("agent_id")` in `RuntimeAuth(...)`.

Replace `_connection_policy` with:

```python
    def _connection_policy(self, auth: RuntimeAuth) -> set[str] | None:
        if auth.api_key is not None:
            return None
        if auth.connection_mode == "selected":
            return set(auth.connection_ids)
        return None
```

Update `_call_browser_tool` policy block (remove preferred):

```python
            api_key_id = self.gateway.api_key_for_connection(connection_id)
            allowed = self._connection_policy(auth)
            if api_key_id is None:
                raise GatewayCallError(
                    "ABM_CONNECTION_FORBIDDEN",
                    "The browser connection is no longer available.",
                    action="open_account_portal",
                )
            if allowed is not None and api_key_id not in allowed:
                raise GatewayCallError(
                    "ABM_CONNECTION_FORBIDDEN",
                    "This browser connection is not included in the current agent binding. "
                    "Adjust it in the console.",
                    action="open_account_portal",
                )
```

Update `_open_browser_session`: replace `preferred, allowed = self._connection_policy(auth)` with `allowed = self._connection_policy(auth)`; in the requested-connection checks replace the `pinned` branch + `allowed` message with:

```python
            if allowed is not None and peer.api_key_id not in allowed:
                raise GatewayCallError(
                    "ABM_CONNECTION_FORBIDDEN",
                    "This browser connection is not included in the current agent binding. "
                    "Adjust it in the console.",
                    action="open_account_portal",
                )
```

and in `acquire_connection_for_session(...)` call set `preferred_api_key_id=None` and `allowed_api_key_ids=allowed`.

Update `_gateway_connection_id`:

```python
        session_id = self._current_mcp_session_id(ctx)
        allowed_api_key_ids = self._connection_policy(auth)

        if session_id:
            return await self.gateway.acquire_connection_for_session(
                user_id=auth.user.id,
                session_id=session_id,
                allowed_api_key_ids=allowed_api_key_ids,
            )

        if auth.auth_kind == "oauth":
            raise GatewayCallError(
                "ABM_BROWSER_SESSION_REQUIRED",
                "This OAuth agent must open a browser session first. "
                "Call browser_open_session.",
                retryable=False,
                action="open_browser_session",
            )
        connections = [
            peer
            for peer in self.gateway.connections_for_user(auth.user.id)
            if allowed_api_key_ids is None or peer.api_key_id in allowed_api_key_ids
        ]
        if not connections:
            raise GatewayCallError(
                "ABM_EXTENSION_OFFLINE",
                "No online browser extension is available for the current account. "
                "Configure an API Key in the extension and connect it first.",
                retryable=True,
                action="open_extension",
            )
        connections.sort(key=lambda peer: peer.last_seen, reverse=True)
        return connections[0].connection_id
```

Also remove the old `pinned` error inside `_connection_policy` (gone) and any other `preferred` references in `_call_browser_tool`/`_open_browser_session`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_oauth_agent_binding.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add abm_server/auth/dependencies.py abm_server/mcp/service.py tests/test_oauth_agent_binding.py
git commit -m "feat: enforce live MCP agent binding on browser tool calls"
```

---

### Task 6: Password Change Option and Account-Level Revocation

**Files:**
- Modify: `abm_server/schemas.py` (`PasswordChangeRequest`)
- Modify: `abm_server/api/routes/auth.py` (`change_password`)
- Modify: `abm_server/mcp/tools.py` (`account_change_password` schema)
- Modify: `abm_server/mcp/service.py` (`_account_change_password`)
- Test: `tests/test_mcp_agents.py`

**Interfaces:**
- Consumes: Task 4 `revoke_user_tokens(except_agent_id=..., reason=...)`, Task 2 `revoke_user_agents`.
- Produces:
  - `PasswordChangeRequest.revoke_agents: bool = True`
  - MCP tool `account_change_password` optional `revokeAgents: bool` (default `True`).
  - Self-service `revoke_agents=true` → all agents revoked reason `password`; `false` → unchanged.
  - MCP tool `revokeAgents=true` → other agents revoked reason `password`, caller agent + tokens intact; `false` → unchanged.
  - Reset password / delete account / admin disable keep calling `revoke_user_tokens(reason="account")`.

- [ ] **Step 1: Write failing tests**

Append to `tests/test_mcp_agents.py`:

```python
def test_self_password_change_revoke_agents_option(
    admin_client: TestClient,
    admin_database: Database,
) -> None:
    headers = _login_headers(admin_client)
    user_id = asyncio.run(_admin_id(admin_database))
    first_id = asyncio.run(
        _seed_api_agent(admin_database, user_id=user_id, client_id="pwd-a", name="Pwd A")
    )

    keep = admin_client.patch(
        "/api/v1/auth/password",
        json={
            "current_password": ADMIN_PASSWORD,
            "new_password": "new-admin-password-456",
            "revoke_agents": False,
        },
        headers=headers,
    )
    assert keep.status_code == 204, keep.text

    async def status(agent_id: str) -> str | None:
        async with admin_database.sessions() as session:
            agent = await session.get(McpAgent, agent_id)
            assert agent is not None
            return agent.revoked_reason

    assert asyncio.run(status(first_id)) is None

    headers = _login_headers_after_password(admin_client)
    second_id = asyncio.run(
        _seed_api_agent(admin_database, user_id=user_id, client_id="pwd-b", name="Pwd B")
    )
    revoke = admin_client.patch(
        "/api/v1/auth/password",
        json={
            "current_password": "new-admin-password-456",
            "new_password": "new-admin-password-789",
            "revoke_agents": True,
        },
        headers=headers,
    )
    assert revoke.status_code == 204, revoke.text
    assert asyncio.run(status(first_id)) == "password"
    assert asyncio.run(status(second_id)) == "password"

    async def account_revoke() -> tuple[str | None, bool]:
        account_agent_id = await _seed_api_agent(
            admin_database,
            user_id=user_id,
            client_id="account-reset",
            name="Account Reset",
        )
        async with admin_database.sessions() as session:
            await admin_client.app.state.oauth_service.revoke_user_tokens(
                session, user_id=user_id, reason="account"
            )
            await session.commit()
            agent = await session.get(McpAgent, account_agent_id)
            tokens = (
                await session.scalars(
                    select(OAuthRefreshToken).where(OAuthRefreshToken.agent_id == account_agent_id)
                )
            ).all()
            assert agent is not None
            return agent.revoked_reason, all(token.revoked_at is not None for token in tokens)

    assert asyncio.run(account_revoke()) == ("account", True)


def _login_headers_after_password(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": "new-admin-password-456"},
    )
    assert response.status_code == 200, response.text
    return {
        "X-CSRF-Token": response.json()["csrfToken"],
        "Origin": "http://testserver",
    }
```

Also add an MCP tool test in `tests/test_oauth_agent_binding.py` (uses helpers there):

```python
def test_mcp_change_password_keeps_caller_agent_when_revoking_others(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    caller = authorize_agent(admin_client, headers, client_name="Caller")
    other = authorize_agent(admin_client, headers, client_name="Other")
    caller_agent_id = _agent_id_for(admin_client, caller["client_id"])
    other_agent_id = _agent_id_for(admin_client, other["client_id"])
    session_headers = mcp_session(
        admin_client,
        headers={"Authorization": f"Bearer {caller['tokens']['access_token']}"},
    )
    result = tool_call(
        admin_client,
        session_headers,
        "account_change_password",
        {"currentPassword": ADMIN_PASSWORD, "newPassword": "new-admin-password-456"},
    )
    assert result["isError"] is False

    async def states() -> tuple[str | None, str | None]:
        async with admin_database.sessions() as session:
            first = await session.get(McpAgent, caller_agent_id)
            second = await session.get(McpAgent, other_agent_id)
            assert first is not None and second is not None
            return first.revoked_reason, second.revoked_reason

    assert asyncio.run(states()) == (None, "password")
    assert mcp_session(
        admin_client,
        headers={"Authorization": f"Bearer {caller['tokens']['access_token']}"},
    )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_mcp_agents.py::test_self_password_change_revoke_agents_option tests/test_oauth_agent_binding.py::test_mcp_change_password_keeps_caller_agent_when_revoking_others -v`
Expected: FAIL (schema rejects/ignores `revoke_agents`, tool schema lacks `revokeAgents`).

- [ ] **Step 3: Implement password changes**

`abm_server/schemas.py`:

```python
class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)
    revoke_agents: bool = True
```

`abm_server/api/routes/auth.py` `change_password` after `revoke_user_sessions(...)`:

```python
    if payload.revoke_agents:
        await request.app.state.oauth_service.revoke_user_tokens(
            db,
            user_id=auth.user.id,
            reason="password",
        )
```

and audit metadata `{"revokeAgents": payload.revoke_agents}`.

`abm_server/mcp/tools.py` `account_change_password`:

```python
    _tool(
        "account_change_password",
        "Change the current account password. Other account sessions are revoked. "
        "revokeAgents controls whether other MCP agents are revoked (default true); "
        "the calling agent stays valid.",
        {
            "currentPassword": {"type": "string", "minLength": 1},
            "newPassword": {"type": "string", "minLength": 10},
            "revokeAgents": {"type": "boolean", "default": True},
        },
        ["currentPassword", "newPassword"],
    ),
```

`abm_server/mcp/service.py` `_account_change_password`:

```python
        revoke_agents = args.get("revokeAgents", True)
        if not isinstance(revoke_agents, bool):
            raise ValueError("revokeAgents must be a boolean.")
```

replace the token revocation block with:

```python
            if revoke_agents:
                await self.oauth.revoke_user_tokens(
                    db,
                    user_id=user.id,
                    except_agent_id=auth.agent_id,
                    reason="password",
                )
```

audit metadata `{"revokeAgents": revoke_agents}`; response message:

```python
                    "Password changed. Other account sessions were revoked"
                    + (" and other MCP agents were revoked." if revoke_agents else ".")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_agents.py tests/test_oauth_agent_binding.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add abm_server/schemas.py abm_server/api/routes/auth.py abm_server/mcp/tools.py abm_server/mcp/service.py tests/test_mcp_agents.py tests/test_oauth_agent_binding.py
git commit -m "feat: add optional MCP agent revocation on password change"
```

---

### Task 7: Cleanup Maintenance and Background Loop

**Files:**
- Modify: `abm_server/config.py`
- Create: `abm_server/mcp/maintenance.py`
- Modify: `abm_server/main.py`
- Test: `tests/test_oauth_maintenance.py`

**Interfaces:**
- Consumes: `McpAgent`, OAuth token/code/pending models, `Settings`.
- Produces:
  - Settings fields `oauth_token_retention_days=7`, `oauth_agent_retention_days=30`.
  - `cleanup_oauth_data(database, settings, *, now=None) -> dict[str, int]` with keys `pending`, `codes`, `agents`, `tokens`.
  - Daily `_oauth_cleanup_loop` started/cancelled in `create_app` lifespan.

- [ ] **Step 1: Write failing cleanup tests**

Create `tests/test_oauth_maintenance.py`:

```python
from __future__ import annotations

import asyncio
from datetime import timedelta

from abm_server.config import Settings
from abm_server.database import Database
from abm_server.mcp.maintenance import cleanup_oauth_data
from abm_server.models import (
    McpAgent,
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthPendingAuthorization,
    OAuthRefreshToken,
    User,
    UserStatus,
    utcnow,
)


async def _seed(database: Database) -> dict[str, str]:
    now = utcnow()
    async with database.sessions() as session:
        user = User(
            email="cleanup@example.com",
            password_hash="hash",
            display_name="Cleanup",
            status=UserStatus.ACTIVE,
        )
        session.add(user)
        await session.flush()

        def agent(name: str, **kwargs) -> McpAgent:
            row = McpAgent(user_id=user.id, client_id=f"client-{name}", name=name, **kwargs)
            session.add(row)
            return row

        revoked_old = agent(
            "revoked-old",
            revoked_at=now - timedelta(days=31),
            revoked_reason="user",
        )
        revoked_fresh = agent(
            "revoked-fresh",
            revoked_at=now - timedelta(days=2),
            revoked_reason="user",
        )
        expired_old = agent("expired-old")
        expired_fresh = agent("expired-fresh")
        active = agent("active")
        abandoned = agent("abandoned", created_at=now - timedelta(hours=1))
        await session.flush()

        session.add_all(
            [
                OAuthPendingAuthorization(
                    id="pending-old",
                    client_id="c",
                    redirect_uri="http://127.0.0.1/cb",
                    redirect_uri_provided_explicitly=True,
                    code_challenge="challenge",
                    scopes=["browser"],
                    expires_at=now - timedelta(minutes=1),
                ),
                OAuthAuthorizationCode(
                    code_hash="code-old",
                    client_id="c",
                    user_id=user.id,
                    agent_id=revoked_old.id,
                    scopes=["browser"],
                    code_challenge="challenge",
                    redirect_uri="http://127.0.0.1/cb",
                    redirect_uri_provided_explicitly=True,
                    expires_at=now - timedelta(hours=1),
                    used_at=now - timedelta(hours=2),
                ),
                OAuthRefreshToken(
                    token_hash="refresh-expired-old",
                    client_id="c",
                    user_id=user.id,
                    agent_id=expired_old.id,
                    scopes=["browser"],
                    expires_at=now - timedelta(days=31),
                ),
                OAuthRefreshToken(
                    token_hash="refresh-expired-fresh",
                    client_id="c",
                    user_id=user.id,
                    agent_id=expired_fresh.id,
                    scopes=["browser"],
                    expires_at=now - timedelta(days=10),
                ),
                OAuthRefreshToken(
                    token_hash="refresh-active-valid",
                    client_id="c",
                    user_id=user.id,
                    agent_id=active.id,
                    scopes=["browser"],
                    expires_at=now + timedelta(days=10),
                ),
                OAuthRefreshToken(
                    token_hash="refresh-active-old-revoked",
                    client_id="c",
                    user_id=user.id,
                    agent_id=active.id,
                    scopes=["browser"],
                    expires_at=now + timedelta(days=10),
                    revoked_at=now - timedelta(days=10),
                ),
                OAuthAccessToken(
                    token_hash="access-active-old",
                    client_id="c",
                    user_id=user.id,
                    agent_id=active.id,
                    scopes=["browser"],
                    expires_at=now - timedelta(days=10),
                ),
                OAuthAccessToken(
                    token_hash="access-active-fresh",
                    client_id="c",
                    user_id=user.id,
                    agent_id=active.id,
                    scopes=["browser"],
                    expires_at=now + timedelta(hours=1),
                ),
            ]
        )
        await session.commit()
        return {
            "revoked_old": revoked_old.id,
            "revoked_fresh": revoked_fresh.id,
            "expired_old": expired_old.id,
            "expired_fresh": expired_fresh.id,
            "active": active.id,
            "abandoned": abandoned.id,
        }


def test_cleanup_oauth_data_respects_retention(database: Database, settings: Settings) -> None:
    asyncio.run(database.create_schema())
    ids = asyncio.run(_seed(database))
    result = asyncio.run(cleanup_oauth_data(database, settings))
    assert result["pending"] == 1
    assert result["codes"] == 1
    assert result["agents"] == 3  # revoked_old + expired_old + abandoned
    assert result["tokens"] >= 2

    async def remaining() -> tuple[set[str], set[str], set[str]]:
        async with database.sessions() as session:
            from sqlalchemy import select

            agents = set((await session.scalars(select(McpAgent.id))).all())
            refresh = set((await session.scalars(select(OAuthRefreshToken.token_hash))).all())
            access = set((await session.scalars(select(OAuthAccessToken.token_hash))).all())
            return agents, refresh, access

    agents, refresh, access = asyncio.run(remaining())
    assert agents == {ids["revoked_fresh"], ids["expired_fresh"], ids["active"]}
    assert "refresh-expired-fresh" in refresh
    assert "refresh-active-valid" in refresh
    assert "refresh-expired-old" not in refresh
    assert "refresh-active-old-revoked" not in refresh
    assert "access-active-old" not in access
    assert "access-active-fresh" in access

    second = asyncio.run(cleanup_oauth_data(database, settings))
    assert second == {"pending": 0, "codes": 0, "agents": 0, "tokens": 0}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_oauth_maintenance.py -v`
Expected: FAIL with `ModuleNotFoundError: abm_server.mcp.maintenance`.

- [ ] **Step 3: Implement settings, cleanup, loop**

`abm_server/config.py` after `oauth_pending_ttl_seconds`:

```python
    oauth_token_retention_days: int = Field(default=7, ge=1, le=3650)
    oauth_agent_retention_days: int = Field(default=30, ge=1, le=3650)
```

Create `abm_server/mcp/maintenance.py`:

```python
"""Retention maintenance for MCP OAuth agents, codes and tokens."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import delete, or_, select

from ..accounts import as_utc
from ..config import Settings
from ..database import Database
from ..models import (
    McpAgent,
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthPendingAuthorization,
    OAuthRefreshToken,
    utcnow,
)


async def cleanup_oauth_data(
    database: Database,
    settings: Settings,
    *,
    now=None,
) -> dict[str, int]:
    moment = now or utcnow()
    token_cutoff = moment - timedelta(days=settings.oauth_token_retention_days)
    agent_cutoff = moment - timedelta(days=settings.oauth_agent_retention_days)
    abandoned_cutoff = moment - timedelta(seconds=settings.oauth_authorization_code_ttl_seconds)
    counts = {"pending": 0, "codes": 0, "agents": 0, "tokens": 0}

    async with database.sessions() as session:
        result = await session.execute(
            delete(OAuthPendingAuthorization).where(OAuthPendingAuthorization.expires_at <= moment)
        )
        counts["pending"] = int(result.rowcount or 0)

        result = await session.execute(
            delete(OAuthAuthorizationCode).where(
                or_(
                    OAuthAuthorizationCode.used_at.is_not(None),
                    OAuthAuthorizationCode.expires_at <= moment,
                )
            )
        )
        counts["codes"] = int(result.rowcount or 0)

        agents = list((await session.scalars(select(McpAgent))).all())
        refresh_by_agent: dict[str, list[OAuthRefreshToken]] = defaultdict(list)
        for token in (await session.scalars(select(OAuthRefreshToken))).all():
            refresh_by_agent[token.agent_id].append(token)

        delete_ids: list[str] = []
        keep_dead_token_agents: list[str] = []
        for agent in agents:
            tokens = refresh_by_agent.get(agent.id, [])
            if agent.revoked_at is not None:
                if as_utc(agent.revoked_at) <= agent_cutoff:
                    delete_ids.append(agent.id)
                continue
            has_valid = any(
                token.revoked_at is None and as_utc(token.expires_at) > moment
                for token in tokens
            )
            if has_valid:
                continue
            if not tokens:
                if as_utc(agent.created_at) <= abandoned_cutoff:
                    delete_ids.append(agent.id)
                continue
            last_dead = max(
                as_utc(token.revoked_at)
                if token.revoked_at is not None
                else as_utc(token.expires_at)
                for token in tokens
            )
            if last_dead <= agent_cutoff:
                delete_ids.append(agent.id)
            else:
                keep_dead_token_agents.append(agent.id)

        if delete_ids:
            for model in (OAuthAccessToken, OAuthRefreshToken, OAuthAuthorizationCode):
                await session.execute(delete(model).where(model.agent_id.in_(delete_ids)))
            result = await session.execute(delete(McpAgent).where(McpAgent.id.in_(delete_ids)))
            counts["agents"] = int(result.rowcount or 0)

        result = await session.execute(
            delete(OAuthAccessToken).where(
                or_(
                    OAuthAccessToken.expires_at <= token_cutoff,
                    OAuthAccessToken.revoked_at <= token_cutoff,
                )
            )
        )
        deleted_tokens = int(result.rowcount or 0)

        refresh_delete = delete(OAuthRefreshToken).where(
            or_(
                OAuthRefreshToken.expires_at <= token_cutoff,
                OAuthRefreshToken.revoked_at <= token_cutoff,
            )
        )
        if keep_dead_token_agents:
            refresh_delete = refresh_delete.where(
                OAuthRefreshToken.agent_id.not_in(keep_dead_token_agents)
            )
        result = await session.execute(refresh_delete)
        counts["tokens"] = deleted_tokens + int(result.rowcount or 0)

        await session.commit()
    return counts
```

Note: `AsyncSession` import is unused in the snippet above if not referenced; remove the import to satisfy ruff.

`abm_server/main.py`:

```python
from .mcp.maintenance import cleanup_oauth_data
```

Add next to `_session_cleanup_loop`:

```python
async def _oauth_cleanup_loop(database: Database, settings: Settings) -> None:
    """Prune expired OAuth agents, codes, and tokens once a day."""

    while True:
        try:
            removed = await cleanup_oauth_data(database, settings)
            if any(removed.values()):
                logger.info("Pruned OAuth data: %s", removed)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the loop alive
            logger.exception("OAuth cleanup failed")
        await asyncio.sleep(24 * 60 * 60)
```

In `lifespan` create it next to `session_cleanup`:

```python
            oauth_cleanup = asyncio.create_task(
                _oauth_cleanup_loop(app_database, app_settings)
            )
```

and in `finally` cancel/await both:

```python
                for task in (session_cleanup, oauth_cleanup):
                    task.cancel()
                for task in (session_cleanup, oauth_cleanup):
                    with suppress(asyncio.CancelledError):
                        await task
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_oauth_maintenance.py -v`
Expected: PASS (it may need `select` imported at top of test file rather than inside; either works).

- [ ] **Step 5: Commit**

```bash
git add abm_server/config.py abm_server/mcp/maintenance.py abm_server/main.py tests/test_oauth_maintenance.py
git commit -m "feat: add OAuth agent cleanup maintenance"
```

---

### Task 8: OAuth Consent Page Removes Browser Selection

**Files:**
- Modify: `abm_server/web/routes.py`
- Modify: `abm_server/web/templates/oauth_consent.html`
- Modify: `abm_server/web/static/oauth-consent.js`
- Modify: `abm_server/web/static/account-i18n.js`
- Test: `tests/test_oauth_agent_binding.py`

**Interfaces:**
- Consumes: Task 4 `approve_authorization(request_id, user=..., session=...)`.
- Produces: consent GET has no `connectionMode` input; consent POST ignores `connectionMode`/`connectionIds`.

- [ ] **Step 1: Write failing consent page test**

Append to `tests/test_oauth_agent_binding.py`:

```python
def test_consent_page_has_no_browser_selection_and_ignores_legacy_fields(
    admin_client: TestClient,
) -> None:
    headers = login_headers(admin_client)
    client_id = register_client(admin_client, name="Consent Client")
    verifier, challenge = pkce_pair()
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    page = admin_client.get(f"/oauth/authorize?request_id={request_id}")
    assert page.status_code == 200
    assert "connectionMode" not in page.text
    assert "pinned-connection" not in page.text
    assert 'data-i18n="consent.connectionsHint"' in page.text
    code = approve(
        admin_client,
        request_id=request_id,
        headers=headers,
        extra={"connectionMode": "pinned", "connectionIds": ["missing-key"]},
    )
    assert code
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_oauth_agent_binding.py::test_consent_page_has_no_browser_selection_and_ignores_legacy_fields -v`
Expected: FAIL (template still contains connectionMode / POST validates missing-key).

- [ ] **Step 3: Implement consent changes**

`abm_server/web/routes.py` (POST decision was already updated in Task 4):
- Remove `from ..api_keys import list_user_api_keys`.
- In `oauth_authorize_page`, remove the gateway/connections loop and drop `"connections": connections` from context.

`abm_server/web/templates/oauth_consent.html`: replace lines 45–86 (`connection-section` block) with:

```html
      <div class="consent-scopes">
        <span class="consent-label" data-i18n="consent.connectionsLabel">可操作的浏览器</span>
        <p class="muted small" data-i18n="consent.connectionsHint">
          默认全部浏览器可用；授权后可在控制台「连接与 Key」中调整该 Agent 的绑定。
        </p>
      </div>
```

`abm_server/web/static/oauth-consent.js`: remove `translateConnections` function and its call; replace the submit handler body with:

```javascript
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const decision = event.submitter?.value === "deny" ? "deny" : "approve";
    const requestId = form.dataset.requestId;
    const buttons = form.querySelectorAll("button");
    buttons.forEach((button) => {
      button.disabled = true;
    });
    try {
      const result = await request("/oauth/authorize", {
        method: "POST",
        body: JSON.stringify({ requestId, decision }),
      });
      window.location.assign(result.redirect);
    } catch (error) {
      showNotice(accountError(error), true);
      buttons.forEach((button) => {
        button.disabled = false;
      });
    }
  });
```

(Keep the `if (form) { ... }` wrapper.)

`abm_server/web/static/account-i18n.js`: in both `en` and `zh` consent blocks remove keys `consent.pinOne`, `consent.pickMany`, `consent.online`, `consent.offline`, `consent.noConnections`, `consent.selectConnection`; add:

en:
```javascript
    "consent.connectionsHint":
      "All browsers are available by default. Adjust this agent's binding in Console → Connections & Keys after authorization.",
```
zh:
```javascript
    "consent.connectionsHint":
      "默认全部浏览器可用；授权后可在控制台「连接与 Key」中调整该 Agent 的绑定。",
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_oauth_agent_binding.py::test_consent_page_has_no_browser_selection_and_ignores_legacy_fields tests/test_workspace_template_i18n.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add abm_server/web/routes.py abm_server/web/templates/oauth_consent.html abm_server/web/static/oauth-consent.js abm_server/web/static/account-i18n.js tests/test_oauth_agent_binding.py
git commit -m "feat: remove browser selection from OAuth consent page"
```

---

### Task 9: Console UI for Agents and Password Option

**Files:**
- Modify: `abm_server/web/templates/console_workspace.html`
- Modify: `abm_server/web/static/workspace-console-connections.js`
- Modify: `abm_server/web/static/workspace-console-account.js`
- Modify: `abm_server/web/static/workspace-i18n.js`
- Test: `tests/test_mcp_agents.py`

**Interfaces:**
- Consumes: Task 3 `/api/v1/mcp-agents` endpoints; existing `/api/v1/api-keys` and `/api/v1/extension/status` payloads.
- Produces: Agents table in `/console/connections`, edit modal, revoke/delete; password form checkbox sends `revoke_agents`.

- [ ] **Step 1: Write failing template/i18n test**

Append to `tests/test_mcp_agents.py`:

```python
def test_console_templates_include_agents_and_password_option() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    template = (root / "abm_server/web/templates/console_workspace.html").read_text(
        encoding="utf-8"
    )
    assert 'id="wsAgentsBody"' in template
    assert 'name="revoke_agents"' in template
    i18n = (root / "abm_server/web/static/workspace-i18n.js").read_text(encoding="utf-8")
    for key in (
        "workspace.agentsTitle",
        "workspace.agentEditTitle",
        "workspace.agentEmpty",
        "workspace.passwordRevokeAgents",
        "workspace.passwordRevokeAgentsHint",
    ):
        assert i18n.count(f'"{key}"') == 2, key
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_mcp_agents.py::test_console_templates_include_agents_and_password_option -v`
Expected: FAIL (missing template ids/keys).

- [ ] **Step 3: Update templates**

In `console_workspace.html` `section == "connections"`, after the API Key `</article>` (inside the left `.ws-stack`) insert:

```html
        <article class="ws-card ws-table-card">
          <div class="ws-card-head" style="padding: 15px 15px 0"><div><h2 data-i18n="workspace.agentsTitle">MCP Agents</h2><p data-i18n="workspace.agentsLead">OAuth 授权创建的 Agent；可改绑可操作的浏览器，修改立即生效。</p></div></div>
          <table class="ws-table">
            <thead><tr><th data-i18n="workspace.agentName">名称</th><th data-i18n="workspace.agentClient">客户端</th><th data-i18n="workspace.agentBrowsers">可操作的浏览器</th><th data-i18n="workspace.lastUsed">最近使用</th><th data-i18n="workspace.keyStatus">状态</th><th><span class="sr-only" data-i18n="workspace.actionsColumn">操作</span></th></tr></thead>
            <tbody id="wsAgentsBody"><tr><td colspan="6"><div class="ws-empty" data-i18n="workspace.loading">读取中…</div></td></tr></tbody>
          </table>
        </article>
```

In `console_workspace.html` `section == "account"`, replace the existing password lead paragraph in the card head with:

```html
          <div class="ws-card-head"><div><h2 data-i18n="workspace.passwordTitle">修改密码</h2><p data-i18n="workspace.passwordLead">修改后会退出其他浏览器会话；可选择同时吊销 MCP Agent。</p></div></div>
```

and inside `<form id="wsPasswordForm">` before the submit button:

```html
            <label class="consent-choice"><input type="checkbox" name="revoke_agents" checked><span data-i18n="workspace.passwordRevokeAgents">同时吊销所有 MCP Agent（需要重新授权）</span></label>
            <p class="ws-hint" data-i18n="workspace.passwordRevokeAgentsHint">取消勾选则现有 Agent 与令牌继续有效。</p>
```

- [ ] **Step 4: Update JS**

`abm_server/web/static/workspace-console-connections.js`:

At top change state line: `const state = { keys: [], connections: [], agents: [], agent: "claude" };`

In `load()` replace with:

```javascript
async function load() {
  try {
    const [keys, extension, agents] = await Promise.all([
      request("/api/v1/api-keys"),
      request("/api/v1/extension/status"),
      request("/api/v1/mcp-agents"),
    ]);
    state.keys = keys || [];
    state.connections = extension.connections || [];
    state.agents = agents || [];
    renderKeys();
    renderExtension();
    renderAgents();
  } catch {
    toast(t("workspace.loadFailed"), true);
  }
}
```

Add before `openCreateKey`:

```javascript
function agentStatusLabel(status) {
  if (status === "revoked") return t("workspace.agentStatusRevoked");
  if (status === "expired") return t("workspace.agentStatusExpired");
  return t("workspace.agentStatusActive");
}

function agentBindingHtml(agent) {
  if (agent.connectionMode === "all") {
    return `<span class="ws-pill">${escapeHtml(t("workspace.agentAllKeys"))}</span>`;
  }
  const keys = agent.connectionKeys || [];
  if (!keys.length) return escapeHtml(t("workspace.agentNoKeys"));
  return keys
    .map((key) => {
      const suffix = key.status === "revoked" ? ` (${escapeHtml(t("workspace.revoked"))})` : "";
      return `${escapeHtml(key.name)} · ${escapeHtml(key.prefix)}${suffix}`;
    })
    .join("<br>");
}

function renderAgents() {
  const body = $("wsAgentsBody");
  if (!state.agents.length) {
    body.innerHTML = `<tr><td colspan="6"><div class="ws-empty">${escapeHtml(t("workspace.agentEmpty"))}</div></td></tr>`;
    return;
  }
  body.innerHTML = state.agents
    .map((agent) => {
      const active = agent.status === "active";
      const statusClass = active
        ? "ws-status-ok"
        : agent.status === "revoked"
          ? "ws-status-bad"
          : "ws-status-warn";
      const actions = active
        ? `<button class="ws-btn ws-btn-small" type="button" data-edit-agent="${escapeHtml(agent.id)}">${escapeHtml(t("workspace.agentEdit"))}</button>
           <button class="ws-btn ws-btn-small ws-btn-danger" type="button" data-revoke-agent="${escapeHtml(agent.id)}">${escapeHtml(t("workspace.revoke"))}</button>`
        : `<button class="ws-btn ws-btn-small ws-btn-danger" type="button" data-delete-agent="${escapeHtml(agent.id)}">${escapeHtml(t("workspace.delete"))}</button>`;
      return `<tr>
        <td><b>${escapeHtml(agent.name)}</b></td>
        <td>${escapeHtml(agent.clientName || "—")}</td>
        <td>${agentBindingHtml(agent)}</td>
        <td>${agent.lastUsedAt ? escapeHtml(formatTime(agent.lastUsedAt)) : escapeHtml(t("workspace.never"))}</td>
        <td><span class="ws-status ${statusClass}">${escapeHtml(agentStatusLabel(agent.status))}</span></td>
        <td class="ws-actions-cell">${actions}</td>
      </tr>`;
    })
    .join("");
  body.querySelectorAll("[data-edit-agent]").forEach((button) => {
    button.addEventListener("click", () => openAgentEditor(button.dataset.editAgent));
  });
  body.querySelectorAll("[data-revoke-agent]").forEach((button) => {
    button.addEventListener("click", () => revokeAgent(button.dataset.revokeAgent));
  });
  body.querySelectorAll("[data-delete-agent]").forEach((button) => {
    button.addEventListener("click", () => deleteAgent(button.dataset.deleteAgent));
  });
}

function openAgentEditor(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  if (!agent) return;
  const keys = state.keys.filter((key) => key.status === "active");
  const selected = new Set(agent.connectionIds || []);
  const onlineIds = new Set(
    state.connections.filter((item) => item.online).map((item) => item.id),
  );
  const options =
    keys
      .map(
        (key) => `<label class="consent-choice">
          <input type="checkbox" name="wsAgentKey" value="${escapeHtml(key.id)}" ${selected.has(key.id) ? "checked" : ""}>
          <span>${escapeHtml(key.name)} · ${escapeHtml(key.prefix)} · ${escapeHtml(onlineIds.has(key.id) ? t("workspace.connected") : t("workspace.offline"))}</span>
        </label>`,
      )
      .join("") || `<p class="muted small">${escapeHtml(t("workspace.noKeys"))}</p>`;
  const modal = openModal(
    `<div class="ws-modal-content">
      <h2>${escapeHtml(t("workspace.agentEditTitle"))}</h2>
      <label class="ws-field">${escapeHtml(t("workspace.agentNameLabel"))}<input class="ws-input" id="wsAgentName" value="${escapeHtml(agent.name)}" maxlength="120"></label>
      <div class="ws-field"><span>${escapeHtml(t("workspace.agentBindingLabel"))}</span>
        <label class="consent-choice"><input type="radio" name="wsAgentMode" value="all" ${agent.connectionMode === "all" ? "checked" : ""}><span>${escapeHtml(t("workspace.agentBindingAll"))}</span></label>
        <label class="consent-choice"><input type="radio" name="wsAgentMode" value="selected" ${agent.connectionMode === "selected" ? "checked" : ""}><span>${escapeHtml(t("workspace.agentBindingSelected"))}</span></label>
        <div id="wsAgentKeys" class="consent-options" ${agent.connectionMode === "selected" ? "" : "hidden"}>${options}</div>
        <p class="ws-hint">${escapeHtml(t("workspace.agentImmediateHint"))}</p>
      </div>
      <div class="ws-actions" style="justify-content:flex-end;margin-top:14px">
        <button class="ws-btn" type="button" data-modal-action="cancel">${escapeHtml(t("workspace.cancel"))}</button>
        <button class="ws-btn ws-btn-primary" type="button" id="wsAgentSave">${escapeHtml(t("workspace.agentSave"))}</button>
      </div>
    </div>`,
    t("workspace.agentEditTitle"),
  );
  const syncMode = () => {
    const mode = modal.querySelector('input[name="wsAgentMode"]:checked')?.value || "all";
    $("wsAgentKeys").hidden = mode !== "selected";
  };
  modal.querySelectorAll('input[name="wsAgentMode"]').forEach((input) => {
    input.addEventListener("change", syncMode);
  });
  modal.onclick = (event) => {
    if (event.target.closest('[data-modal-action="cancel"]')) closeModal();
  };
  $("wsAgentSave").addEventListener("click", async () => {
    const name = $("wsAgentName").value.trim();
    if (!name) return toast(t("workspace.agentNameRequired"), true);
    const mode = modal.querySelector('input[name="wsAgentMode"]:checked')?.value || "all";
    const connectionIds =
      mode === "selected"
        ? Array.from(
            modal.querySelectorAll('input[name="wsAgentKey"]:checked'),
            (input) => input.value,
          )
        : [];
    try {
      await request(`/api/v1/mcp-agents/${encodeURIComponent(agent.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ name, connectionMode: mode, connectionIds }),
      });
      closeModal();
      toast(t("workspace.agentSaved"));
      await load();
    } catch (error) {
      toast(error?.message || t("workspace.agentEditFailed"), true);
    }
  });
}

function revokeAgent(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  confirmAction(
    t("workspace.agentRevokeTitle"),
    t("workspace.agentRevokeBody", { name: agent?.name || "" }),
    async () => {
      try {
        await request(`/api/v1/mcp-agents/${agentId}/revoke`, { method: "POST" });
        toast(t("workspace.agentRevoked"));
        await load();
      } catch (error) {
        toast(error?.message || t("workspace.agentRevokeFailed"), true);
      }
    },
  );
}

function deleteAgent(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  confirmAction(
    t("workspace.agentDeleteTitle"),
    t("workspace.agentDeleteBody", { name: agent?.name || "" }),
    async () => {
      try {
        await request(`/api/v1/mcp-agents/${agentId}`, { method: "DELETE" });
        toast(t("workspace.agentDeleted"));
        await load();
      } catch (error) {
        toast(error?.message || t("workspace.agentDeleteFailed"), true);
      }
    },
  );
}
```

`abm_server/web/static/workspace-console-account.js`: in password submit handler compute `const revokeAgents = Boolean(event.target.elements.revoke_agents?.checked);` and include `revoke_agents: revokeAgents` in JSON body.

- [ ] **Step 5: Add i18n keys (both `en` and `zh` blocks)**

Insert after `workspace.agentLead` in each language dictionary in `workspace-i18n.js`:

en:
```javascript
    "workspace.agentsTitle": "MCP Agents",
    "workspace.agentsLead": "Agents created by OAuth authorization. Rebind browser access at any time; changes apply immediately.",
    "workspace.agentName": "Name",
    "workspace.agentClient": "Client",
    "workspace.agentBrowsers": "Browser access",
    "workspace.agentAllKeys": "All keys",
    "workspace.agentNoKeys": "No browser available",
    "workspace.agentStatusActive": "Active",
    "workspace.agentStatusRevoked": "Revoked",
    "workspace.agentStatusExpired": "Expired",
    "workspace.agentEdit": "Edit",
    "workspace.agentEmpty": "Agents appear here after an MCP client completes OAuth authorization.",
    "workspace.agentEditTitle": "Edit agent",
    "workspace.agentNameLabel": "Name",
    "workspace.agentBindingLabel": "Browser access",
    "workspace.agentBindingAll": "All browsers",
    "workspace.agentBindingSelected": "Selected API keys",
    "workspace.agentImmediateHint": "Changes apply to the next MCP request immediately.",
    "workspace.agentSave": "Save",
    "workspace.agentSaved": "Agent saved.",
    "workspace.agentNameRequired": "Enter an agent name.",
    "workspace.agentEditFailed": "Could not update the agent.",
    "workspace.agentRevokeTitle": "Revoke this agent?",
    "workspace.agentRevokeBody": "{name} loses access immediately; MCP clients must authorize again.",
    "workspace.agentRevoked": "Agent revoked.",
    "workspace.agentRevokeFailed": "Could not revoke the agent.",
    "workspace.agentDeleteTitle": "Delete this agent?",
    "workspace.agentDeleteBody": "{name} and its tokens are removed permanently.",
    "workspace.agentDeleted": "Agent deleted.",
    "workspace.agentDeleteFailed": "Could not delete the agent.",
    "workspace.passwordRevokeAgents": "Also revoke all MCP agents (requires reauthorization)",
    "workspace.passwordRevokeAgentsHint": "Leave unchecked to keep existing agents and tokens valid.",
```

zh:
```javascript
    "workspace.agentsTitle": "MCP Agents",
    "workspace.agentsLead": "OAuth 授权创建的 Agent；可改绑可操作的浏览器，修改立即生效。",
    "workspace.agentName": "名称",
    "workspace.agentClient": "客户端",
    "workspace.agentBrowsers": "可操作的浏览器",
    "workspace.agentAllKeys": "全部 Key",
    "workspace.agentNoKeys": "无可用浏览器",
    "workspace.agentStatusActive": "活跃",
    "workspace.agentStatusRevoked": "已吊销",
    "workspace.agentStatusExpired": "已过期",
    "workspace.agentEdit": "编辑",
    "workspace.agentEmpty": "在 MCP 客户端完成 OAuth 授权后会出现在这里。",
    "workspace.agentEditTitle": "编辑 Agent",
    "workspace.agentNameLabel": "名称",
    "workspace.agentBindingLabel": "可操作的浏览器",
    "workspace.agentBindingAll": "全部浏览器",
    "workspace.agentBindingSelected": "指定 API Key",
    "workspace.agentImmediateHint": "修改后下一个 MCP 请求立即生效。",
    "workspace.agentSave": "保存",
    "workspace.agentSaved": "Agent 已保存。",
    "workspace.agentNameRequired": "请输入 Agent 名称。",
    "workspace.agentEditFailed": "更新 Agent 失败。",
    "workspace.agentRevokeTitle": "吊销这个 Agent？",
    "workspace.agentRevokeBody": "{name} 会立即失去访问权限，MCP 客户端需要重新授权。",
    "workspace.agentRevoked": "Agent 已吊销。",
    "workspace.agentRevokeFailed": "吊销 Agent 失败。",
    "workspace.agentDeleteTitle": "删除这个 Agent？",
    "workspace.agentDeleteBody": "{name} 及其令牌会被永久删除。",
    "workspace.agentDeleted": "Agent 已删除。",
    "workspace.agentDeleteFailed": "删除 Agent 失败。",
    "workspace.passwordRevokeAgents": "同时吊销所有 MCP Agent（需要重新授权）",
    "workspace.passwordRevokeAgentsHint": "取消勾选则现有 Agent 与令牌继续有效。",
```

Also update `workspace.passwordLead` in both blocks:

en: `"Changing it signs out other browser sessions; you can also revoke all MCP agents."`
zh: `"修改后会退出其他浏览器会话；可选择同时吊销 MCP Agent。"`

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_agents.py tests/test_workspace_template_i18n.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add abm_server/web/templates/console_workspace.html abm_server/web/static/workspace-console-connections.js abm_server/web/static/workspace-console-account.js abm_server/web/static/workspace-i18n.js tests/test_mcp_agents.py
git commit -m "feat: add MCP Agents console UI and password revoke option"
```

---

### Task 10: Documentation and Public Copy

**Files:**
- Modify: `docs/mcp-agent-guide.md`
- Modify: `docs/detailed-design.md`
- Modify: `docs/data-flow.md`
- Modify: `docs/architecture.md`
- Modify: `abm_server/web/templates/landing.html`
- Modify: `abm_server/web/templates/mcp-guide.html`
- Modify: `abm_server/web/static/landing.js`
- Modify: `abm_server/web/static/guide.js`

**Interfaces:**
- Consumes: none.
- Produces: docs/copy consistent with Task 8 consent removal and Task 3/9 agent management.

- [ ] **Step 1: Update docs**

- `docs/mcp-agent-guide.md` section 1 "补充约定": add bullet:
  - 「OAuth 授权页不再选择浏览器；每次授权创建一个 MCP Agent，默认 `connection_mode=all`。绑定关系可在控制台「连接与 Key」中查看与调整，调整后下一个 `/mcp` 请求生效；错误 `ABM_CONNECTION_FORBIDDEN` 的 `action` 为 `open_account_portal`。」
  - Update `account_change_password` row in 2.4 table: `修改密码（可选 revokeAgents，默认吊销其他 Agent，调用方 Agent 保留）`.
- `docs/detailed-design.md` line 14: replace with:
  `- **mcp_agents / oauth_clients / oauth_authorization_codes / oauth_access_tokens / oauth_refresh_tokens**：MCP OAuth 2.1 动态客户端注册、PKCE 授权码与 MCP Agent 绑定表（connection_mode = all|selected，API Key 粒度，改绑实时生效）。` Update section 1 heading migration range `0001`–`0020`.
- `docs/data-flow.md` line 65: replace with `Browser->>OAuth: POST /oauth/authorize (用户确认授权；创建默认全部可用的 MCP Agent)`; optionally add line after OAuth token response: `Agent->>OAuth: 控制台 PATCH /api/v1/mcp-agents/{id} 实时改绑`.
- `docs/architecture.md` line 103 table: replace model list with `McpAgent`, `OAuthClient`, `OAuthAuthorizationCode`, `OAuthAccessToken`, `OAuthRefreshToken`.

- [ ] **Step 2: Update landing/mcp-guide copy**

- `abm_server/web/static/landing.js` en:
  - `install.step3.body`: `"In your MCP client, connect to <code>{issuer}/mcp</code> and sign in with OAuth. Browser access defaults to all browsers and can be adjusted in the console."`
  - `mcp.lead`: `"The MCP client discovers the server and completes browser sign-in automatically. After consent, bind the agent to all browsers or specific API keys from the console."`
  - `mcp.key.body`: `"Each agent can use all browsers or a selected set of API keys. Changes take effect on the next request. Each browser task gets a server-issued browserSessionId so parallel work does not collide."`
- zh counterparts (in `landing.html` static fallbacks and `landing.js` zh block):
  - install step3: `"在 MCP 客户端中连接 <code>{issuer}/mcp</code> 并使用 OAuth 登录。授权后默认可操作全部浏览器，可在控制台调整绑定。"`
  - mcp.lead: `"MCP 客户端自动发现并完成浏览器登录；授权后可在控制台把 Agent 绑定到全部浏览器或指定 API Key。"`
  - mcp.key.body: `"每个 Agent 可使用全部浏览器或指定一组 API Key，调整后下一个请求生效。每个浏览器任务通过服务端生成的 browserSessionId 隔离。"`
- `abm_server/web/static/guide.js` en `auth.oauth.note`: `"The authorization flow opens the ABM sign-in page. After sign-in, the consent page shows the client name and scopes; the new agent defaults to all browsers. Adjust its binding in Console → Connections & Keys at any time. Browser tools acquire an exclusive connection through a server-issued browserSessionId; a connection already held by another task returns ABM_CONNECTION_BUSY."`; update `tool.account_change_password` to mention revokeAgents.
- zh `auth.oauth.note`: `"授权过程中会打开 ABM 登录页。登录后同意页只确认客户端名称和 scopes；新 Agent 默认可使用全部浏览器。可随时在控制台「连接与 Key」中调整绑定。浏览器工具通过服务端生成的 browserSessionId 独占一个连接；连接已被其他任务占用时返回 ABM_CONNECTION_BUSY。"`
- `abm_server/web/templates/mcp-guide.html` static English fallback for `auth.oauth.note`: replace the old two-sentence block with the exact new English `auth.oauth.note` string from `guide.js` above.
- `abm_server/web/templates/landing.html` static English fallbacks: replace `install.step3.body`, `mcp.lead`, and `mcp.key.body` with the exact new English strings from `landing.js` above (removing "consent page lets you choose", "fixed browser or a pool", "browser connections").

- [ ] **Step 3: Verify docs don't mention removed modes**

Run: `grep -rn "pinned\|allowlist\|auto/pool\|choose.*browser connection\|选择连接策略" docs abm_server/web/templates abm_server/web/static --include='*.md' --include='*.html' --include='*.js'`
Expected: no hits except `docs/superpowers/specs/` and `docs/superpowers/plans/` (design/plan history).

- [ ] **Step 4: Run template i18n test and commit**

Run: `python -m pytest tests/test_workspace_template_i18n.py -v`
Expected: PASS.

```bash
git add docs abm_server/web/templates/landing.html abm_server/web/templates/mcp-guide.html abm_server/web/static/landing.js abm_server/web/static/guide.js
git commit -m "docs: update MCP agent binding docs and copy"
```

---

### Task 11: Update `abm-cloud` Tests and Full Verification

**Files:**
- Modify: `abm-cloud/tests/test_oauth.py`
- Modify: `abm-cloud/tests/test_mcp_integration.py`

**Interfaces:**
- Consumes: Task 3 `/api/v1/mcp-agents` API; Task 4 OAuth flow; Task 5 runtime.
- Produces: cloud OAuth suite passes with agent binding model.

- [ ] **Step 1: Update `consent()` helper**

In `abm-cloud/tests/test_oauth.py`:
- Delete `connection_mode` / `connection_ids` parameters from `consent()` and remove body fields.
- Delete the old `test_oauth_connection_policy_rejects_unknown_key` (consent no longer validates keys); replace with a test that rejects invalid console PATCH after authorization (covered in core, but keep a simple replacement):

```python
def test_oauth_consent_ignores_browser_fields(admin_client: TestClient) -> None:
    csrf = login_admin(admin_client)
    client_id = register_client(admin_client)["client_id"]
    _, challenge = pkce_pair()
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    response = admin_client.post(
        "/oauth/authorize",
        json={
            "requestId": request_id,
            "decision": "approve",
            "connectionMode": "pinned",
            "connectionIds": ["missing-key"],
        },
        headers=csrf,
    )
    assert response.status_code == 200, response.text
```

- [ ] **Step 2: Rewrite agent-binding tests**

Replace `test_oauth_connection_policy_persists_across_refresh` with:

```python
def test_agent_binding_is_managed_in_console_and_survives_refresh(
    admin_client: TestClient,
    admin_database: Database,
) -> None:
    csrf = login_admin(admin_client)
    first_key = admin_client.post(
        "/api/v1/api-keys", json={"name": "Bound A"}, headers=csrf
    )
    second_key = admin_client.post(
        "/api/v1/api-keys", json={"name": "Bound B"}, headers=csrf
    )
    assert first_key.status_code == 201 and second_key.status_code == 201
    first_id = first_key.json()["id"]
    second_id = second_key.json()["id"]

    client_id = register_client(admin_client)["client_id"]
    verifier, challenge = pkce_pair()
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    decision = consent(admin_client, request_id=request_id, headers=csrf)
    code = parse_qs(urlsplit(decision["redirect"]).query)["code"][0]
    tokens = exchange_code(admin_client, client_id=client_id, code=code, verifier=verifier)

    agents = admin_client.get("/api/v1/mcp-agents").json()
    agent = next(item for item in agents if item["clientId"] == client_id)
    assert agent["connectionMode"] == "all"

    patched = admin_client.patch(
        f"/api/v1/mcp-agents/{agent['id']}",
        json={"connectionMode": "selected", "connectionIds": [first_id, second_id]},
        headers=csrf,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["connectionIds"] == [first_id, second_id]

    refreshed = admin_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    refreshed_tokens = refreshed.json()

    async def token_agent(raw_token: str, model) -> str:
        async with admin_database.sessions() as session:
            row = await session.scalar(
                select(model).where(model.token_hash == digest_token(raw_token))
            )
            assert row is not None
            return row.agent_id

    assert asyncio.run(token_agent(refreshed_tokens["access_token"], OAuthAccessToken)) == agent["id"]
    assert asyncio.run(token_agent(refreshed_tokens["refresh_token"], OAuthRefreshToken)) == agent["id"]
```

Update `oauth_mcp_headers`:

```python
def oauth_mcp_headers(
    client: TestClient,
    *,
    csrf: dict[str, str] | None = None,
    connection_mode: str | None = None,
    connection_ids: list[str] | None = None,
) -> dict[str, str]:
    csrf = csrf or login_admin(client)
    client_id = register_client(client)["client_id"]
    verifier, challenge = pkce_pair()
    request_id = start_authorization(client, client_id=client_id, challenge=challenge)
    decision = consent(client, request_id=request_id, headers=csrf)
    code = parse_qs(urlsplit(decision["redirect"]).query)["code"][0]
    tokens = exchange_code(client, client_id=client_id, code=code, verifier=verifier)
    if connection_mode is not None:
        agents = client.get("/api/v1/mcp-agents").json()
        agent = next(item for item in agents if item["clientId"] == client_id)
        response = client.patch(
            f"/api/v1/mcp-agents/{agent['id']}",
            json={
                "connectionMode": connection_mode,
                "connectionIds": connection_ids or [],
            },
            headers=csrf,
        )
        assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {tokens['access_token']}"}
```

Note callers in cloud tests currently pass `connection_mode="pool"`; change all `"pool"` to `"selected"` in `test_oauth.py` (lines ~874, ~1052 and any other helper uses; grep `connection_mode="pool"`).

In `abm-cloud/tests/test_mcp_integration.py` line ~128 remove `"connectionMode": "auto"` from the decision JSON:

```python
    decision = await client.post(
        "/oauth/authorize",
        json={"requestId": request_id, "decision": "approve"},
        headers={**csrf_header(client), "Origin": base_url},
    )
```

- [ ] **Step 3: Run the cloud OAuth suites**

Run from `abm-cloud`:
```bash
python -m pytest tests/test_oauth.py tests/test_mcp_integration.py -v
```
Expected: PASS.

- [ ] **Step 4: Run full verification in both repositories**

From `abm-server`:
```bash
python -m pytest
python -m ruff check .
python -m ruff format --check .
```
From `abm-cloud`:
```bash
python -m pytest
python -m ruff check .
python -m ruff format --check .
```
Expected: all pass. If formatting fails, run `python -m ruff format .` in the failing repo and re-run.

- [ ] **Step 5: Commit**

```bash
cd ../abm-cloud
git add tests/test_oauth.py tests/test_mcp_integration.py
git commit -m "test: update OAuth tests for MCP agent binding"
```