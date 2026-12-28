from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from abm_server.database import Database
from abm_server.errors import ApiError
from abm_server.mcp.agents import (
    agent_status,
    delete_agent,
    list_agents,
    remove_key_from_agents,
    revoke_agent,
    update_agent,
)
from abm_server.models import (
    AccountAuditEvent,
    ApiKey,
    McpAgent,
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

        await update_agent(
            session,
            user=user,
            agent_id=agent_id,
            connection_mode="selected",
            connection_ids=[active_id],
        )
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
    assert active.status_code == 201
    active_id = active.json()["id"]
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
