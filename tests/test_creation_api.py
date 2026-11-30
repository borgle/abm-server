from __future__ import annotations


def login(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "admin-password-123"},
    )
    assert response.status_code == 200, response.text
    token = client.cookies.get("abm_csrf")
    assert token
    return token


def _headers(token: str) -> dict[str, str]:
    return {"x-csrf-token": token}


def test_brand_kit_roundtrip(client) -> None:
    token = login(client)
    response = client.get("/api/v1/creation/brand-kit")
    assert response.status_code == 200
    assert response.json()["brandKit"]["brandLabel"] == ""

    update = client.put(
        "/api/v1/creation/brand-kit",
        headers=_headers(token),
        json={
            "brandLabel": "Studio",
            "accentColor": "#ff5500",
            "tonePrompt": "warm and direct",
            "xhsCtaFooter": "收藏这篇",
        },
    )
    assert update.status_code == 200, update.text
    body = update.json()["brandKit"]
    assert body["brandLabel"] == "Studio"
    assert body["accentColor"] == "#ff5500"
    assert body["xhsCtaFooter"] == "收藏这篇"


def test_channel_crud_via_api(client) -> None:
    token = login(client)
    listing = client.get("/api/v1/creation/channels")
    assert listing.status_code == 200
    assert len(listing.json()["items"]) >= 7

    created = client.post(
        "/api/v1/creation/channels",
        headers=_headers(token),
        json={
            "id": "my_blog",
            "name": "My Blog",
            "content": {"platform": "my_blog", "titleMax": 80},
            "render": {"renderer": "structured_text"},
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["channel"]["id"] == "my_blog"

    exported = client.get("/api/v1/creation/channels/my_blog/export")
    assert exported.status_code == 200
    assert exported.json()["channel"]["schema"] == "abm.channel/1"

    updated = client.put(
        "/api/v1/creation/channels/my_blog",
        headers=_headers(token),
        json={"name": "Renamed"},
    )
    assert updated.status_code == 200
    assert updated.json()["channel"]["name"] == "Renamed"

    deleted = client.delete(
        "/api/v1/creation/channels/my_blog", headers=_headers(token)
    )
    assert deleted.status_code == 204

    reserved = client.delete(
        "/api/v1/creation/channels/xiaohongshu", headers=_headers(token)
    )
    assert reserved.status_code == 409
