"""The hosted edition is delivered as a plugin: keep that seam honest.

The open-source tree never imports ``abm_cloud``. Multi-user behaviour is
supplied by an ``EditionPlugin`` discovered at runtime, so this module installs
an in-process stub plugin, boots a hosted app, and checks the capability
contract from both sides (single hides everything, hosted exposes it).
"""

from __future__ import annotations

import asyncio
import html
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

import abm_server.spi as spi
from abm_server.config import Settings
from abm_server.database import Database
from abm_server.main import create_app
from abm_server.quotas import Limits


class StubHostedPlugin(spi.EditionPlugin):
    name = "hosted"
    multi_user = True

    def api_router(self) -> APIRouter | None:
        return APIRouter()

    def quota_policy(self, settings: Settings):
        class _Policy:
            async def limits(self, session, user, config=None) -> Limits:
                return Limits()

            async def browser_limits(self, session, user):
                return (5, 3, 1)

        return _Policy()

    def tier_for(self, user, now=None) -> str:
        return "free"


@pytest.fixture
def hosted_plugin() -> Iterator[None]:
    spi.register_edition_plugin(StubHostedPlugin())
    try:
        yield
    finally:
        spi.unregister_edition_plugin("hosted")


def _hosted_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'hosted.db'}",
        session_cookie_secure=False,
        bootstrap_admin_email="admin@example.com",
        bootstrap_admin_password="admin-password-123",
        creation_secret_key="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
        media_root=str(tmp_path / "media"),
        edition="hosted",
    )


@pytest.fixture
def hosted_client(hosted_plugin: None, tmp_path: Path) -> Iterator[TestClient]:
    settings = _hosted_settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.create_schema())
    with TestClient(create_app(settings, database)) as test_client:
        yield test_client


def _sign_in(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "admin-password-123"},
    )
    assert response.status_code == 200, response.text
    token = client.cookies.get("abm_csrf")
    assert token
    return token


CAPABILITY_FLAGS = ("adminUsers", "approvals", "audit", "plans", "multiUser")


def _caps(page_html: str) -> dict[str, bool]:
    marker = "data-caps='"
    assert marker in page_html, "the workspace shell must expose capabilities"
    return json.loads(html.unescape(page_html.split(marker)[1].split("'")[0]))


def test_capability_payload_covers_every_flag(client: TestClient) -> None:
    """The web client gates nav and panels on `caps`; nothing may go missing."""
    _sign_in(client)
    caps = _caps(client.get("/admin/overview").text)
    for flag in CAPABILITY_FLAGS:
        assert flag in caps, f"caps is missing {flag}: {caps}"
    # Single edition: local audit stays on, the rest is hosted-only.
    assert caps == {
        "adminUsers": False,
        "approvals": False,
        "audit": True,
        "plans": False,
        "multiUser": False,
    }


@pytest.mark.parametrize("section", ["users", "approvals"])
def test_single_edition_gates_multi_user_pages(client: TestClient, section: str) -> None:
    _sign_in(client)
    assert client.get(f"/admin/{section}").status_code == 404


@pytest.mark.parametrize("section", ["users", "approvals"])
def test_hosted_edition_serves_multi_user_pages(hosted_client: TestClient, section: str) -> None:
    _sign_in(hosted_client)
    assert hosted_client.get(f"/admin/{section}").status_code == 200


def test_hosted_edition_enables_registration(hosted_client: TestClient) -> None:
    assert hosted_client.get("/register").status_code == 200


def test_hosted_edition_reports_every_capability_true(hosted_client: TestClient) -> None:
    _sign_in(hosted_client)
    page = hosted_client.get("/admin/overview").text
    caps = _caps(page)
    assert caps == {flag: True for flag in CAPABILITY_FLAGS}
    assert "/admin/users" in page
    assert "/admin/approvals" in page


def test_single_edition_hides_multi_user_navigation(client: TestClient) -> None:
    _sign_in(client)
    page = client.get("/admin/overview").text
    assert "/admin/users" not in page
    assert "/admin/approvals" not in page


def test_hosted_resolution_still_needs_a_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a plugin the app must refuse to start, not silently degrade."""
    monkeypatch.setattr(spi, "hosted_plugin_available", lambda: False)
    from abm_server.editions import resolve_edition

    with pytest.raises(RuntimeError, match="requires a hosted edition plugin"):
        resolve_edition("hosted")
