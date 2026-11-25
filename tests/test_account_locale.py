"""The account remembers the UI language so email can pick one language."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _login(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "admin-password-123"},
    )
    assert response.status_code == 200
    token = client.cookies.get("abm_csrf")
    assert token
    return token


def test_login_stores_the_client_language(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@example.com",
            "password": "admin-password-123",
            "locale": "en",
        },
    )
    assert response.status_code == 200
    assert response.json()["user"]["locale"] == "en"

    client.cookies.clear()
    second = client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@example.com",
            "password": "admin-password-123",
            "locale": "zh",
        },
    )
    assert second.status_code == 200
    assert second.json()["user"]["locale"] == "zh"


def test_login_ignores_unknown_locale(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@example.com",
            "password": "admin-password-123",
            "locale": "klingon",
        },
    )
    assert response.status_code == 200
    assert response.json()["user"]["locale"] is None


def test_locale_endpoint_persists_after_relogin(client: TestClient) -> None:
    csrf = _login(client)
    updated = client.post(
        "/api/v1/auth/locale",
        json={"locale": "en"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    assert updated.json()["locale"] == "en"

    client.cookies.clear()
    relogin = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "admin-password-123"},
    )
    assert relogin.json()["user"]["locale"] == "en"


def test_locale_endpoint_rejects_unknown_language(client: TestClient) -> None:
    csrf = _login(client)
    response = client.post(
        "/api/v1/auth/locale",
        json={"locale": "fr"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ABM_VALIDATION_ERROR"


def test_locale_endpoint_requires_csrf(client: TestClient) -> None:
    _login(client)
    response = client.post("/api/v1/auth/locale", json={"locale": "zh"})
    assert response.status_code in (401, 403)
