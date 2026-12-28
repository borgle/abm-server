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
