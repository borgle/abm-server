from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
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
