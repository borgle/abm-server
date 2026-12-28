from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketState

from abm_server.extension_gateway import GatewayPeer
from abm_server.models import (
    McpAgent,
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthRefreshToken,
    utcnow,
)

MCP_ACCEPT = "application/json, text/event-stream"
SCOPES = "browser account:read account:write"
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-password-123"


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


def login_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {
        "X-CSRF-Token": response.json()["csrfToken"],
        "Origin": "http://testserver",
    }


def register_client(client: TestClient, *, name: str = "Test Agent") -> str:
    response = client.post(
        "/register",
        json={
            "client_name": name,
            "redirect_uris": ["http://127.0.0.1:9999/callback"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": SCOPES,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["client_id"]


def start_authorization(client: TestClient, *, client_id: str, challenge: str) -> str:
    response = client.get(
        "/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:9999/callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "state-1",
            "scope": SCOPES,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    return parse_qs(urlsplit(location).query)["request_id"][0]


def approve(
    client: TestClient,
    *,
    request_id: str,
    headers: dict[str, str],
    extra: dict | None = None,
) -> str:
    page = client.get(f"/oauth/authorize?request_id={request_id}")
    assert page.status_code == 200, page.text
    body = {"requestId": request_id, "decision": "approve", **(extra or {})}
    response = client.post("/oauth/authorize", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return parse_qs(urlsplit(response.json()["redirect"]).query)["code"][0]


def exchange_code(client: TestClient, *, client_id: str, code: str, verifier: str) -> dict:
    response = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://127.0.0.1:9999/callback",
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def authorize_agent(
    client: TestClient,
    headers: dict[str, str],
    *,
    client_name: str = "Test Agent",
    extra: dict | None = None,
) -> dict:
    client_id = register_client(client, name=client_name)
    verifier, challenge = pkce_pair()
    request_id = start_authorization(client, client_id=client_id, challenge=challenge)
    code = approve(client, request_id=request_id, headers=headers, extra=extra)
    tokens = exchange_code(client, client_id=client_id, code=code, verifier=verifier)
    return {"client_id": client_id, "tokens": tokens}


def mcp_session(client: TestClient, *, headers: dict[str, str]) -> dict[str, str]:
    request_headers = {"Accept": MCP_ACCEPT, **headers}
    response = client.post(
        "/mcp",
        headers=request_headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        },
    )
    assert response.status_code == 200, response.text
    session_id = response.headers["mcp-session-id"]
    protocol_version = response.json()["result"]["protocolVersion"]
    session_headers = {
        **request_headers,
        "mcp-session-id": session_id,
        "mcp-protocol-version": protocol_version,
    }
    initialized = client.post(
        "/mcp",
        headers=session_headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert initialized.status_code == 200, initialized.text
    return session_headers


def mcp_rpc(
    client: TestClient,
    *,
    headers: dict[str, str],
    method: str,
    params: dict | None = None,
    request_id: int = 2,
) -> dict:
    payload: dict = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    response = client.post("/mcp", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert "error" not in data, data
    return data["result"]


def tool_call(
    client: TestClient,
    headers: dict[str, str],
    name: str,
    arguments: dict | None = None,
    request_id: int = 2,
) -> dict:
    return mcp_rpc(
        client,
        headers=headers,
        method="tools/call",
        params={"name": name, "arguments": arguments or {}},
        request_id=request_id,
    )


def test_authorization_creates_agent_and_tokens_reference_it(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    verifier, challenge = pkce_pair()
    client_id = register_client(admin_client, name="Claude Code")
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    code = approve(
        admin_client,
        request_id=request_id,
        headers=headers,
        extra={"connectionMode": "pinned", "connectionIds": ["ignored"]},
    )

    async def code_agent() -> McpAgent:
        async with admin_database.sessions() as session:
            row = await session.scalar(
                select(OAuthAuthorizationCode).where(
                    OAuthAuthorizationCode.agent_id.is_not(None)
                )
            )
            assert row is not None
            agent = await session.get(McpAgent, row.agent_id)
            assert agent is not None
            assert agent.connection_mode == "all"
            assert agent.connection_ids == []
            assert agent.name == "Claude Code"
            return agent

    agent = asyncio.run(code_agent())
    exchange_code(admin_client, client_id=client_id, code=code, verifier=verifier)

    async def token_agents() -> tuple[str, str]:
        async with admin_database.sessions() as session:
            access = await session.scalar(
                select(OAuthAccessToken).where(OAuthAccessToken.agent_id == agent.id)
            )
            refresh = await session.scalar(
                select(OAuthRefreshToken).where(OAuthRefreshToken.agent_id == agent.id)
            )
            assert access is not None and refresh is not None
            return access.agent_id, refresh.agent_id

    assert asyncio.run(token_agents()) == (agent.id, agent.id)


def test_reauthorization_replaces_same_client_agents_only(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    client_id = register_client(admin_client, name="Same Client")
    verifier, challenge = pkce_pair()
    first_request = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    first_code = approve(admin_client, request_id=first_request, headers=headers)
    first_tokens = exchange_code(
        admin_client, client_id=client_id, code=first_code, verifier=verifier
    )

    other = authorize_agent(admin_client, headers, client_name="Other Client")

    verifier2, challenge2 = pkce_pair()
    second_request = start_authorization(admin_client, client_id=client_id, challenge=challenge2)
    second_code = approve(admin_client, request_id=second_request, headers=headers)
    second_tokens = exchange_code(
        admin_client, client_id=client_id, code=second_code, verifier=verifier2
    )

    async def agents() -> list[McpAgent]:
        async with admin_database.sessions() as session:
            rows = await session.scalars(
                select(McpAgent).where(McpAgent.client_id == client_id).order_by(McpAgent.created_at)
            )
            return list(rows.all())

    agents_list = asyncio.run(agents())
    assert len(agents_list) == 2
    assert agents_list[0].revoked_at is not None
    assert agents_list[0].revoked_reason == "reauthorized"
    assert agents_list[1].revoked_at is None

    async def token_revoked(raw_token: str) -> bool:
        from abm_server.auth.security import digest_token

        async with admin_database.sessions() as session:
            row = await session.scalar(
                select(OAuthAccessToken).where(
                    OAuthAccessToken.token_hash == digest_token(raw_token)
                )
            )
            assert row is not None
            return row.revoked_at is not None

    assert asyncio.run(token_revoked(first_tokens["access_token"])) is True
    assert asyncio.run(token_revoked(second_tokens["access_token"])) is False
    assert other["tokens"]["access_token"]


def test_revoked_agent_invalidates_access_and_refresh(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    created = authorize_agent(admin_client, headers, client_name="Revocable")
    client_id = created["client_id"]
    tokens = created["tokens"]

    async def revoke() -> None:
        async with admin_database.sessions() as session:
            agent = await session.scalar(select(McpAgent))
            assert agent is not None
            agent.revoked_at = utcnow()
            agent.revoked_reason = "user"
            await session.commit()

    asyncio.run(revoke())

    provider = admin_client.app.state.oauth_service.provider
    assert asyncio.run(provider.load_access_token(tokens["access_token"])) is None
    refresh = admin_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert refresh.status_code == 400
    assert refresh.json()["error"] == "invalid_grant"


def test_access_claims_use_live_agent_binding(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    created = authorize_agent(admin_client, headers, client_name="Live Binding")
    token = created["tokens"]["access_token"]

    async def switch_binding() -> None:
        async with admin_database.sessions() as session:
            agent = await session.scalar(select(McpAgent))
            assert agent is not None
            agent.connection_mode = "selected"
            agent.connection_ids = ["key-x"]
            await session.commit()

    asyncio.run(switch_binding())
    access = asyncio.run(
        admin_client.app.state.oauth_service.provider.load_access_token(token)
    )
    assert access is not None
    assert access.claims["connection_mode"] == "selected"
    assert access.claims["connection_ids"] == ["key-x"]
    assert access.claims["agent_id"]
