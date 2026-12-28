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
