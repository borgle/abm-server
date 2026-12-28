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
            delete(OAuthPendingAuthorization)
            .where(OAuthPendingAuthorization.expires_at <= moment)
            .execution_options(synchronize_session=False)
        )
        counts["pending"] = int(result.rowcount or 0)

        result = await session.execute(
            delete(OAuthAuthorizationCode)
            .where(
                or_(
                    OAuthAuthorizationCode.used_at.is_not(None),
                    OAuthAuthorizationCode.expires_at <= moment,
                )
            )
            .execution_options(synchronize_session=False)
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
                token.revoked_at is None and as_utc(token.expires_at) > moment for token in tokens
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
                await session.execute(
                    delete(model)
                    .where(model.agent_id.in_(delete_ids))
                    .execution_options(synchronize_session=False)
                )
            result = await session.execute(
                delete(McpAgent)
                .where(McpAgent.id.in_(delete_ids))
                .execution_options(synchronize_session=False)
            )
            counts["agents"] = int(result.rowcount or 0)

        result = await session.execute(
            delete(OAuthAccessToken)
            .where(
                or_(
                    OAuthAccessToken.expires_at <= token_cutoff,
                    OAuthAccessToken.revoked_at <= token_cutoff,
                )
            )
            .execution_options(synchronize_session=False)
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
        result = await session.execute(refresh_delete.execution_options(synchronize_session=False))
        counts["tokens"] = deleted_tokens + int(result.rowcount or 0)

        await session.commit()
    return counts
