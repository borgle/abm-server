from fastapi import APIRouter

from .routes import (
    admin,
    api_keys,
    auth,
    creation,
    creation_media,
    extension_ws,
    mcp_agents,
    notices,
    runtime,
    usage,
    video,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(api_keys.router)
api_router.include_router(mcp_agents.router)
api_router.include_router(admin.router)
api_router.include_router(creation.router)
api_router.include_router(creation_media.router)
api_router.include_router(runtime.router)
api_router.include_router(notices.router)
api_router.include_router(usage.router)
api_router.include_router(extension_ws.router)
api_router.include_router(video.router)
