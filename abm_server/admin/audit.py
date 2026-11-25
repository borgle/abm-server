"""Read access to the account audit trail for the administration console."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from ..models import AccountAuditEvent, User


def _like_pattern(value: str) -> str:
    return f"%{value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%"


async def list_audit_events(
    session: AsyncSession,
    *,
    limit: int = 20,
    offset: int = 0,
    since: datetime | None = None,
    event_type: str | None = None,
    query: str | None = None,
) -> tuple[list[dict], int]:
    actor_user = aliased(User)
    subject_user = aliased(User)

    stmt = (
        select(AccountAuditEvent, actor_user.display_name, subject_user.display_name)
        .outerjoin(actor_user, actor_user.id == AccountAuditEvent.actor_user_id)
        .outerjoin(subject_user, subject_user.id == AccountAuditEvent.subject_user_id)
    )
    if since is not None:
        stmt = stmt.where(AccountAuditEvent.created_at >= since)
    if event_type:
        stmt = stmt.where(AccountAuditEvent.event_type == event_type)
    if query:
        pattern = _like_pattern(query)
        stmt = stmt.where(
            AccountAuditEvent.event_type.ilike(pattern, escape="\\")
            | actor_user.display_name.ilike(pattern, escape="\\")
            | subject_user.display_name.ilike(pattern, escape="\\")
            | actor_user.email.ilike(pattern, escape="\\")
            | subject_user.email.ilike(pattern, escape="\\")
        )

    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = (
        await session.execute(
            stmt.order_by(AccountAuditEvent.created_at.desc()).limit(limit).offset(offset)
        )
    ).all()

    items = [
        {
            "id": event.id,
            "actor_user_id": event.actor_user_id,
            "actor_name": actor_name,
            "subject_user_id": event.subject_user_id,
            "subject_name": subject_name,
            "api_key_id": event.api_key_id,
            "event_type": event.event_type,
            "metadata": event.event_metadata or {},
            "created_at": event.created_at,
        }
        for event, actor_name, subject_name in rows
    ]
    return items, int(total or 0)
