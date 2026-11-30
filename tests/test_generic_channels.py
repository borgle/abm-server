from __future__ import annotations

import pytest

from abm_server.config import Settings
from abm_server.creation.channels import (
    ChannelValidationError,
    get_registry,
    reset_registry,
)
from abm_server.creation.channels.hub import (
    create_channel,
    delete_channel,
    export_channel,
    import_channel,
    list_channels,
    resolve_channel,
    update_channel,
)
from abm_server.creation.channels.manifest import ChannelManifest
from abm_server.database import Database
from abm_server.errors import ApiError
from abm_server.models import User


def test_builtin_presets_register_seven_channels() -> None:
    registry = get_registry()
    ids = registry.ids()
    expected = {
        "xiaohongshu",
        "wechat",
        "zhihu",
        "shipinhao",
        "x_thread",
        "linkedin_carousel",
        "newsletter_html",
    }
    assert expected <= set(ids)
    assert registry.get("xiaohongshu").render.renderer == "paged_cards"
    assert registry.get("wechat").render.renderer == "inline_html"


def test_registry_aliases_and_unknown() -> None:
    registry = get_registry()
    assert registry.get("xhs").id == "xiaohongshu"
    assert registry.get("wechat_html").id == "wechat"
    with pytest.raises(ApiError) as exc:
        registry.require("nope")
    assert exc.value.code == "ABM_CHANNEL_UNKNOWN"


def test_manifest_roundtrip_and_validation() -> None:
    manifest = ChannelManifest.from_dict(
        {
            "id": "my_channel",
            "name": "My Channel",
            "content": {"platform": "my_channel", "titleMax": 40},
            "render": {"renderer": "structured_text", "options": {"postLimit": 200}},
        }
    )
    payload = manifest.to_dict()
    assert payload["schema"] == "abm.channel/1"
    assert payload["content"]["titleMax"] == 40
    restored = ChannelManifest.from_dict(payload)
    assert restored.id == "my_channel"
    assert restored.content.title_max == 40

    with pytest.raises(ChannelValidationError):
        ChannelManifest(id="Bad Id", name="x").validate()
    with pytest.raises(ChannelValidationError):
        ChannelManifest.from_dict(
            {"id": "ok_id", "name": "x", "render": {"renderer": "nope"}}
        )


def test_registry_rejects_builtin_override() -> None:
    reset_registry()
    registry = get_registry()
    with pytest.raises(ApiError):
        registry.register(ChannelManifest(id="xiaohongshu", name="dup"))
    reset_registry()


async def _seed(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'channels.db'}",
        bootstrap_admin_email=None,
        bootstrap_admin_password=None,
        creation_secret_key="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
        media_root=str(tmp_path / "media"),
    )
    database = Database(settings)
    await database.create_schema()
    async with database.sessions() as session:
        user = User(
            email="channels@example.com",
            password_hash="x",
            display_name="Channels",
            status="active",
        )
        session.add(user)
        await session.flush()
        await session.commit()
        return database, user


async def test_channel_crud_import_export(tmp_path) -> None:
    database, user = await _seed(tmp_path)
    async with database.sessions() as session:
        rows = await list_channels(session, user)
        assert len(rows) == 7
        manifest = ChannelManifest.from_dict(
            {"id": "podcast", "name": "Podcast", "content": {"platform": "podcast"}}
        )
        created = await create_channel(session, user, manifest.to_dict())
        assert created.slug == "podcast"
        await session.commit()

        resolved = await resolve_channel(session, user, "podcast")
        assert resolved.id == "podcast"

        updated = await update_channel(
            session, user, "podcast", {"name": "Podcast 2"}
        )
        assert updated.name == "Podcast 2"
        await session.commit()

        exported = await export_channel(session, user, "podcast")
        assert exported["schema"] == "abm.channel/1"

        imported = await import_channel(session, user, exported, overwrite=True)
        assert imported.slug == "podcast"

        with pytest.raises(ApiError):
            await delete_channel(session, user, "xiaohongshu")

        await delete_channel(session, user, "podcast")
        await session.commit()
    await database.dispose()
