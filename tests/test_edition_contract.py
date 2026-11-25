"""The hosted edition is delivered as a private package: keep that seam honest.

The open-source tree only ships ``ABM_EDITION=single``. Everything multi-user is
reached through lazy ``import abm_cloud...`` calls guarded by ``edition.*``
capabilities, so a mistake here is invisible in the public build until a hosted
deployment starts. This module makes the seam executable: it installs a stub
``abm_cloud`` package that implements exactly the symbols the open-source code
imports, boots a hosted app, and checks the capability contract from both sides
(single hides everything, hosted exposes it).
"""

from __future__ import annotations

import asyncio
import html
import json
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import abm_server.editions as editions
from abm_server.config import Settings
from abm_server.database import Database
from abm_server.main import create_app

# Every symbol the open-source tree imports from the private package, with the
# shape the call sites expect. If a new `import abm_cloud` appears without being
# added here, the hosted test fails loudly with ImportError.
STUB_MODULES = {
    "__init__.py": "",
    "plans.py": """
        from __future__ import annotations


        class PlanQuotaPolicy:
            def __init__(self, settings) -> None:
                self.settings = settings

            async def limits(self, session, user, config=None):
                from abm_server.quotas import Limits

                return Limits()

            async def browser_limits(self, session, user):
                return (5, 3, 1)


        PRO_WECHAT_THEMES: dict[str, str] = {}
        PRO_XHS_STYLES: dict[str, str] = {}

        async def resolve_chat(*args, **kwargs):
            return None

        async def resolve_image(*args, **kwargs):
            return None

        async def ensure_provider_unused(*args, **kwargs):
            return None

        def check_theme_access(*args, **kwargs) -> bool:
            return True

        def resolve_brand_label(*args, **kwargs) -> str | None:
            return None
    """,
    "accounts.py": """
        from __future__ import annotations

        from abm_server.errors import ApiError

        async def register_user(session, **kwargs):
            raise ApiError(403, "ABM_REGISTRATION_DISABLED", "stub")

        async def register_social_user(session, **kwargs):
            raise ApiError(403, "ABM_REGISTRATION_DISABLED", "stub")

        async def update_registration_approval(session, *, value, actor) -> None:
            return None

        def tier_for(user, now=None) -> str:
            return "free"
    """,
    "social.py": """
        def public_provider_descriptors(settings) -> list:
            return []
    """,
    "api.py": """
        from fastapi import APIRouter

        api_router = APIRouter()
    """,
    "mcp.py": """
        from abm_server.errors import ApiError

        async def call_admin_tool(service, name, args, auth):
            raise ApiError(404, "ABM_TOOL_NOT_FOUND", "stub")
    """,
}


@pytest.fixture
def stub_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "cloud_pkgs"
    package = root / "abm_cloud"
    package.mkdir(parents=True)
    for name, source in STUB_MODULES.items():
        (package / name).write_text(textwrap.dedent(source), encoding="utf-8")
    monkeypatch.syspath_prepend(str(root))
    import importlib

    importlib.invalidate_caches()
    yield package
    for module_name in [name for name in sys.modules if name.startswith("abm_cloud")]:
        del sys.modules[module_name]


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
def hosted_client(stub_cloud: Path, tmp_path: Path) -> Iterator[TestClient]:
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


def test_hosted_resolution_still_needs_the_private_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the package the app must refuse to start, not silently degrade."""
    real_find_spec = editions.importlib.util.find_spec

    def fake(name: str, *args, **kwargs):  # type: ignore[no-untyped-def]
        if name == "abm_cloud":
            return None
        return real_find_spec(name, *args, **kwargs)

    monkeypatch.setattr(editions.importlib.util, "find_spec", fake)
    with pytest.raises(RuntimeError, match="requires the private abm_cloud package"):
        editions.resolve_edition("hosted")
