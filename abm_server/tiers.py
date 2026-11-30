"""Account tier lookup.

The open-source edition has a single local tier. Hosted deployments resolve
free/pro from plan code and expiry via the private cloud package.
"""

from __future__ import annotations

from datetime import datetime

from .config import Settings
from .models import User

LOCAL_TIER = "local"


def tier_for(user: User, settings: Settings, now: datetime | None = None) -> str:
    from .spi import plugin_for_settings

    return plugin_for_settings(settings).tier_for(user, now)


def is_pro_tier(tier: str) -> bool:
    return tier == "pro"
