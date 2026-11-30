from __future__ import annotations

import asyncio

import httpx
import pytest

from abm_server.config import Settings
from abm_server.creation import generation
from abm_server.creation.brand_kit import sanitize_css_color, upsert_brand_kit
from abm_server.creation.channels.manifest import ChannelManifest
from abm_server.creation.media import assert_image_quota
from abm_server.creation.render_pool import ChromiumRenderPool
from abm_server.errors import ApiError, QuotaExceededError
from abm_server.main import create_app
from abm_server.models import User
from abm_server.quotas import Limits
from abm_server.spi import EditionPlugin, register_edition_plugin, reset_edition_plugins


def _hosted_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"edition": "hosted"})


def test_entry_url_must_be_http_or_https() -> None:
    base = {
        "id": "custom_channel",
        "name": "Custom",
        "render": {"renderer": "paged_cards"},
    }
    bad_urls = (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "chrome://settings",
        "data:text/html,x",
    )
    for bad in bad_urls:
        with pytest.raises(ValueError):
            ChannelManifest.from_dict({**base, "publish": {"editorUrl": bad}})
    ok = ChannelManifest.from_dict({**base, "publish": {"editorUrl": "https://example.com/new"}})
    assert ok.publish.editor_url == "https://example.com/new"


def test_css_color_sanitizer_blocks_injection() -> None:
    assert sanitize_css_color("#abc") == "#abc"
    assert sanitize_css_color("#A1B2C3") == "#A1B2C3"
    assert sanitize_css_color("rgb(10, 20, 30)") == "rgb(10, 20, 30)"
    assert sanitize_css_color("rebeccapurple") == "rebeccapurple"
    assert sanitize_css_color("red; } </style><script>alert(1)</script>") is None
    assert sanitize_css_color("url(javascript:alert(1))") is None


def test_brand_kit_rejects_unsafe_accent_color(database) -> None:
    async def run() -> None:
        await database.create_schema()
        async with database.sessions() as session:
            user = User(email="kit@example.com", password_hash="x", display_name="Kit")
            session.add(user)
            await session.commit()
            with pytest.raises(ApiError):
                await upsert_brand_kit(
                    session,
                    user,
                    {"accent_color": "red; } </style><script>alert(1)</script>"},
                )

    asyncio.run(run())


def test_custom_channel_plan_limit_enforced_in_service(database, settings) -> None:
    class LimitedPlugin(EditionPlugin):
        name = "hosted"
        multi_user = True

        async def custom_channels_limit(self, session, user):
            return 1

    register_edition_plugin(LimitedPlugin(), replace=True)
    try:
        async def run() -> None:
            from abm_server.creation.channels import hub

            await database.create_schema()
            hosted = _hosted_settings(settings)
            async with database.sessions() as session:
                user = User(email="chan@example.com", password_hash="x", display_name="C")
                session.add(user)
                await session.commit()
                await hub.create_channel(
                    session,
                    user,
                    {"id": "first_channel", "name": "First"},
                    settings=hosted,
                )
                with pytest.raises(QuotaExceededError) as exc:
                    await hub.create_channel(
                        session,
                        user,
                        {"id": "second_channel", "name": "Second"},
                        settings=hosted,
                    )
                assert exc.value.metric == "custom_channels"
                assert exc.value.limit == 1

        asyncio.run(run())
    finally:
        reset_edition_plugins()


def test_generation_overflow_charges_three_credits_with_reason(monkeypatch) -> None:
    calls: list[dict] = []

    class CapturePlugin(EditionPlugin):
        name = "hosted"

        async def consume_quota_or_credits(self, session, user, **kwargs):
            calls.append(kwargs)
            return {"source": "credits"}

    plugin = CapturePlugin()
    monkeypatch.setattr(generation, "plugin_for_settings", lambda settings: plugin)

    class ScalarSession:
        def __init__(self, values):
            self.values = iter(values)

        async def scalar(self, _query):
            return next(self.values)

    user = User(id="u1", email="u@example.com", password_hash="x", display_name="U")
    limits = Limits(generations_per_day=1, tokens_per_month=100)
    asyncio.run(
        generation._assert_quota(
            ScalarSession([1, 0]),
            user,
            limits,
            Settings(),
            credit_cost=3,
            reason="ai_repurpose",
        )
    )
    assert calls and calls[0]["amount"] == 3
    assert calls[0]["note"] == "ai_repurpose"


def test_image_storage_limit_cannot_be_bypassed_with_credits(monkeypatch) -> None:
    calls: list[dict] = []

    class CapturePlugin(EditionPlugin):
        name = "hosted"

        async def consume_quota_or_credits(self, session, user, **kwargs):
            calls.append(kwargs)
            return {"source": "credits"}

    plugin = CapturePlugin()
    monkeypatch.setattr("abm_server.spi.hosted_plugin_available", lambda: True)
    monkeypatch.setattr("abm_server.spi.plugin_for_settings", lambda settings: plugin)

    class ScalarSession:
        def __init__(self, values):
            self.values = iter(values)

        async def scalar(self, _query):
            return next(self.values)

    user = User(id="u2", email="i@example.com", password_hash="x", display_name="I")
    limits = Limits(storage_bytes=100, images_per_day=1)

    with pytest.raises(ApiError) as exc:
        asyncio.run(
            assert_image_quota(
                ScalarSession([150, 0]),
                user,
                limits,
                incoming_bytes=0,
                settings=Settings(),
                requested=1,
            )
        )
    assert exc.value.status_code == 413
    assert calls == []


def test_image_daily_limit_charges_ten_credits(monkeypatch) -> None:
    calls: list[dict] = []

    class CapturePlugin(EditionPlugin):
        name = "hosted"

        async def consume_quota_or_credits(self, session, user, **kwargs):
            calls.append(kwargs)
            return {"source": "credits"}

    plugin = CapturePlugin()
    monkeypatch.setattr("abm_server.spi.hosted_plugin_available", lambda: True)
    monkeypatch.setattr("abm_server.spi.plugin_for_settings", lambda settings: plugin)

    class ScalarSession:
        def __init__(self, values):
            self.values = iter(values)

        async def scalar(self, _query):
            return next(self.values)

    user = User(id="u3", email="i2@example.com", password_hash="x", display_name="I")
    limits = Limits(storage_bytes=1000, images_per_day=1)
    asyncio.run(
        assert_image_quota(
            ScalarSession([0, 0, 5]),
            user,
            limits,
            incoming_bytes=0,
            settings=Settings(),
            requested=2,
        )
    )
    assert calls and calls[0]["amount"] == 20
    assert calls[0]["note"] == "ai_image"


def _metrics_app(settings: Settings, token: str):
    tuned = settings.model_copy(
        update={
            "metrics_enabled": True,
            "metrics_token": token,
            "bootstrap_admin_email": None,
            "bootstrap_admin_password": None,
        }
    )
    return create_app(tuned, None)


def test_metrics_endpoint_rejects_public_unauthenticated(database, settings) -> None:
    asyncio.run(database.create_schema())
    app = _metrics_app(settings, "metrics-secret")

    async def run() -> None:
        transport = httpx.ASGITransport(app=app, client=("8.8.8.8", 4242))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            denied = await client.get("/metrics")
            assert denied.status_code == 403
            allowed = await client.get(
                "/metrics", headers={"authorization": "Bearer metrics-secret"}
            )
            assert allowed.status_code == 200
            assert allowed.headers["content-type"].startswith("text/plain")

    asyncio.run(run())


def test_render_pool_rebinds_across_event_loops() -> None:
    class FakeElement:
        async def screenshot(self, type="png"):
            return b"png"

    class FakeLocator:
        async def count(self):
            return 1

        def nth(self, _index):
            return FakeElement()

    class FakePage:
        def is_closed(self):
            return False

        async def set_viewport_size(self, _size):
            return None

        async def set_content(self, _html, wait_until="load"):
            return None

        async def wait_for_function(self, *_args, **_kwargs):
            return None

        def locator(self, _selector):
            return FakeLocator()

        async def close(self):
            return None

    class FakeBrowser:
        async def new_page(self):
            return FakePage()

    pool = ChromiumRenderPool(concurrency=1)

    async def fake_browser():
        return FakeBrowser()

    pool._ensure_browser = fake_browser  # type: ignore[method-assign]

    async def first() -> list[bytes]:
        return await pool.render("<html></html>")

    async def second() -> list[bytes]:
        return await pool.render("<html></html>")

    assert asyncio.run(first()) == [b"png"]
    assert asyncio.run(second()) == [b"png"]


def test_wechat_signature_html_is_escaped() -> None:
    from abm_server.creation.layout import parse_blocks, render_wechat

    rendered = render_wechat(
        "Title",
        parse_blocks("<script>alert(1)</script>\n\n<img src=x onerror=alert(2)>"),
    )
    assert "<script>alert(1)</script>" not in rendered
    assert "<img src=x onerror=alert(2)>" not in rendered
