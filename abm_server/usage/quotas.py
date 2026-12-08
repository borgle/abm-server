from __future__ import annotations

from typing import Any

from ..config import Settings
from ..tiers import LOCAL_TIER


def quota_for_plan(plan: str, settings: Settings) -> dict[str, int]:
    if plan == LOCAL_TIER:
        # Single-user edition: the commercial free tier must never apply here.
        return {
            "toolCalls": settings.local_tool_calls_per_month,
            "videoBytes": settings.local_video_bytes_per_month,
            "videoJobs": settings.local_video_jobs_per_month,
        }
    pro = plan in {"pro", "max"}
    return {
        "toolCalls": settings.quota_tool_calls_pro if pro else settings.quota_tool_calls_free,
        "videoBytes": settings.quota_video_bytes_pro if pro else settings.quota_video_bytes_free,
        "videoJobs": settings.quota_video_jobs_pro if pro else settings.quota_video_jobs_free,
    }


def quota_status(totals: dict[str, int], quota: dict[str, int]) -> dict[str, Any]:
    def item(used: int, limit: int) -> dict[str, Any]:
        if limit <= 0:
            # A non-positive limit means unlimited (see ``exceeded_metrics``),
            # so usage never counts as over quota.
            return {
                "used": used,
                "limit": limit,
                "percent": 0.0,
                "over": False,
            }
        return {
            "used": used,
            "limit": limit,
            "percent": round(min(used / limit * 100, 999.9), 1),
            "over": used > limit,
        }

    return {
        "toolCalls": item(totals.get("toolCalls", 0), quota["toolCalls"]),
        "videoBytes": item(totals.get("videoBytes", 0), quota["videoBytes"]),
        "videoJobs": item(totals.get("videoJobs", 0), quota["videoJobs"]),
    }
