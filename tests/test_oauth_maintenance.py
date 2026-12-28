from __future__ import annotations

import asyncio
from datetime import timedelta

from sqlalchemy import select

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
    assert result["agents"] == 3
    assert result["tokens"] >= 2

    async def remaining() -> tuple[set[str], set[str], set[str]]:
        async with database.sessions() as session:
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
