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


async def _revoke_tokens_for_agents(session: AsyncSession, agent_ids: list[str], now) -> None:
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
            raise ApiError(400, "ABM_VALIDATION_ERROR", "connectionMode must be all or selected.")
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
