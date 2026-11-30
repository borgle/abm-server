"""Thin core wrapper for the registration approval toggle.

The implementation lives in ``abm_cloud.accounts``. Without the
private cloud package the call fails, which keeps the open-source build
single-user only.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User


async def update_registration_approval(
    session: AsyncSession,
    *,
    value: bool,
    actor: User,
) -> None:
    from ..spi import get_edition_plugin

    await get_edition_plugin("hosted").update_registration_approval(
        session, value=value, actor=actor
    )
