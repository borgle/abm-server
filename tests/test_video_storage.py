from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from abm_server.config import Settings
from abm_server.storage import LocalStorage
from abm_server.video.service import VideoJob, VideoService


class NoopGateway:
    async def call_tool(self, **kwargs):
        return {}


def test_video_service_materializes_from_object_storage(tmp_path) -> None:
    settings = Settings(
        bootstrap_admin_email=None,
        bootstrap_admin_password=None,
        video_temp_dir=str(tmp_path / "temp"),
        video_staging_backend="object",
        video_staging_prefix="staging",
        media_root=str(tmp_path / "media"),
    )
    storage = LocalStorage(settings.media_root)
    service = VideoService(NoopGateway(), settings, storage=storage)
    async def run() -> bytes:
        job = VideoJob(
            id="job-1",
            api_key_id="k",
            file_name="a.mp4",
            file_type="video/mp4",
            file_size=4,
            total_chunks=1,
            delivery="url",
            token="t",
            created_at=datetime.now(UTC),
        )
        await storage.put("staging/job-1.bin", b"data", content_type="video/mp4")
        await service._ensure_local(job)
        assert job.path
        return await asyncio.to_thread(lambda: open(job.path, "rb").read())

    assert asyncio.run(run()) == b"data"
