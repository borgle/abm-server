from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import time
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from mcp.server.auth.provider import AuthorizationCode
from pydantic import AnyUrl
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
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
    assert initialized.status_code in (200, 202), initialized.text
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
                select(OAuthAuthorizationCode).where(OAuthAuthorizationCode.agent_id.is_not(None))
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
                select(McpAgent)
                .where(McpAgent.client_id == client_id)
                .order_by(McpAgent.created_at)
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
    access = asyncio.run(admin_client.app.state.oauth_service.provider.load_access_token(token))
    assert access is not None
    assert access.claims["connection_mode"] == "selected"
    assert access.claims["connection_ids"] == ["key-x"]
    assert access.claims["agent_id"]


class _FakeWebSocket:
    client_state = WebSocketState.CONNECTED

    async def send_json(self, _message: dict) -> None:
        return None

    async def close(self, code: int = 1000, reason: str = "") -> None:
        return None


def _agent_id_for(client: TestClient, client_id: str) -> str:
    agents = client.get("/api/v1/mcp-agents").json()
    matches = [item for item in agents if item["clientId"] == client_id]
    assert matches
    return matches[0]["id"]


def test_live_rebinding_narrows_and_widens_runtime_access(
    admin_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = login_headers(admin_client)
    key_a = admin_client.post("/api/v1/api-keys", json={"name": "A"}, headers=headers).json()
    key_b = admin_client.post("/api/v1/api-keys", json={"name": "B"}, headers=headers).json()

    status = admin_client.get(
        "/api/v1/session/status",
        headers={"Authorization": f"Bearer {key_a['plaintext']}"},
    )
    user_id = status.json()["account"]["id"]
    gateway = admin_client.app.state.extension_gateway
    for index, item in enumerate([key_a, key_b]):
        peer = GatewayPeer(
            websocket=_FakeWebSocket(),  # type: ignore[arg-type]
            api_key_id=item["id"],
            user_id=user_id,
            extension_id=f"extension-{index}",
            extension_version="3.0.0",
            connected_at=datetime.now(UTC),
            last_seen=datetime.now(UTC),
            capabilities={"sharedSessions": True},
        )
        admin_client.portal.call(gateway.register, peer)
    calls: list[str] = []

    async def fake_call_tool(
        *,
        connection_id: str | None = None,
        api_key_id: str | None = None,
        name: str,
        arguments: dict,
        context: dict | None = None,
        timeout_ms: int | None = None,
    ) -> dict:
        del name, arguments, context, timeout_ms
        selected = connection_id or api_key_id or ""
        calls.append(selected)
        return {"content": [{"type": "text", "text": selected}]}

    monkeypatch.setattr(gateway, "call_tool", fake_call_tool)

    created = authorize_agent(admin_client, headers, client_name="Rebind Agent")
    client_id = created["client_id"]
    agent_id = _agent_id_for(admin_client, client_id)
    oauth_headers = {"Authorization": f"Bearer {created['tokens']['access_token']}"}
    session_headers = mcp_session(admin_client, headers=oauth_headers)

    first = tool_call(
        admin_client, session_headers, "browser_navigate", {"url": "https://example.com"}
    )
    assert first["isError"] is False
    first_selected = first["content"][0]["text"]
    assert first_selected in {key_a["id"], key_b["id"]}

    narrowed = admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "selected", "connectionIds": [key_b["id"]]},
        headers=headers,
    )
    assert narrowed.status_code == 200

    second = tool_call(
        admin_client, session_headers, "browser_navigate", {"url": "https://example.com"}
    )
    assert second["isError"] is False
    assert calls[-1] == key_b["id"]

    opened = tool_call(admin_client, session_headers, "browser_open_session", {}, request_id=10)
    assert opened["isError"] is False, opened
    session_id = opened["structuredContent"]["browserSessionId"]
    assert opened["structuredContent"]["connectionId"] == key_b["id"]

    admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "selected", "connectionIds": [key_a["id"]]},
        headers=headers,
    )
    forbidden = tool_call(
        admin_client,
        session_headers,
        "browser_navigate",
        {"url": "https://example.com", "browserSessionId": session_id},
        request_id=11,
    )
    assert forbidden["isError"] is True
    assert forbidden["structuredContent"]["error"]["code"] == "ABM_CONNECTION_FORBIDDEN"
    assert forbidden["structuredContent"]["error"]["action"] == "open_account_portal"

    reopened = tool_call(admin_client, session_headers, "browser_open_session", {}, request_id=12)
    assert reopened["isError"] is False
    assert reopened["structuredContent"]["connectionId"] == key_a["id"]

    admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "selected", "connectionIds": []},
        headers=headers,
    )
    none_left = tool_call(admin_client, session_headers, "browser_open_session", {}, request_id=13)
    assert none_left["isError"] is True
    assert none_left["structuredContent"]["error"]["code"] == "ABM_EXTENSION_OFFLINE"

    admin_client.patch(
        f"/api/v1/mcp-agents/{agent_id}",
        json={"connectionMode": "all"},
        headers=headers,
    )
    restored = tool_call(admin_client, session_headers, "browser_open_session", {}, request_id=14)
    assert restored["isError"] is False


def test_mcp_change_password_keeps_caller_agent_when_revoking_others(
    admin_client: TestClient,
    admin_database,
) -> None:
    headers = login_headers(admin_client)
    caller = authorize_agent(admin_client, headers, client_name="Caller")
    other = authorize_agent(admin_client, headers, client_name="Other")
    caller_agent_id = _agent_id_for(admin_client, caller["client_id"])
    other_agent_id = _agent_id_for(admin_client, other["client_id"])
    session_headers = mcp_session(
        admin_client,
        headers={"Authorization": f"Bearer {caller['tokens']['access_token']}"},
    )
    result = tool_call(
        admin_client,
        session_headers,
        "account_change_password",
        {"currentPassword": ADMIN_PASSWORD, "newPassword": "new-admin-password-456"},
    )
    assert result["isError"] is False, result

    async def states() -> tuple[str | None, str | None]:
        async with admin_database.sessions() as session:
            first = await session.get(McpAgent, caller_agent_id)
            second = await session.get(McpAgent, other_agent_id)
            assert first is not None and second is not None
            return first.revoked_reason, second.revoked_reason

    assert asyncio.run(states()) == (None, "password")
    assert mcp_session(
        admin_client,
        headers={"Authorization": f"Bearer {caller['tokens']['access_token']}"},
    )


def test_consent_page_has_no_browser_selection_and_ignores_legacy_fields(
    admin_client: TestClient,
) -> None:
    headers = login_headers(admin_client)
    client_id = register_client(admin_client, name="Consent Client")
    verifier, challenge = pkce_pair()
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    page = admin_client.get(f"/oauth/authorize?request_id={request_id}")
    assert page.status_code == 200
    assert "connectionMode" not in page.text
    assert "pinned-connection" not in page.text
    assert 'data-i18n="consent.connectionsHint"' in page.text
    code = approve(
        admin_client,
        request_id=request_id,
        headers=headers,
        extra={"connectionMode": "pinned", "connectionIds": ["missing-key"]},
    )
    assert code


def test_concurrent_authorization_code_exchange_is_single_use(
    admin_client: TestClient,
) -> None:
    headers = login_headers(admin_client)
    verifier, challenge = pkce_pair()
    client_id = register_client(admin_client, name="Race Client")
    request_id = start_authorization(admin_client, client_id=client_id, challenge=challenge)
    code = approve(admin_client, request_id=request_id, headers=headers)
    service = admin_client.app.state.oauth_service

    async def race() -> list[object]:
        client_info = await service.provider.get_client(client_id)
        assert client_info is not None
        auth_code = AuthorizationCode(
            code=code,
            scopes=SCOPES.split(),
            expires_at=time.time() + 300,
            client_id=client_id,
            code_challenge=challenge,
            redirect_uri=AnyUrl("http://127.0.0.1:9999/callback"),
            redirect_uri_provided_explicitly=True,
            subject=None,
        )
        return list(
            await asyncio.gather(
                service.provider.exchange_authorization_code(client_info, auth_code),
                service.provider.exchange_authorization_code(client_info, auth_code),
                return_exceptions=True,
            )
        )

    results = asyncio.run(race())
    successes = [item for item in results if not isinstance(item, Exception)]
    assert len(successes) == 1, results


def test_load_access_token_survives_last_used_commit_failure(
    admin_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = login_headers(admin_client)
    created = authorize_agent(admin_client, headers, client_name="Last Used")
    provider = admin_client.app.state.oauth_service.provider

    async def failing_commit(_self) -> None:
        raise SQLAlchemyError("database is locked")

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    access = asyncio.run(provider.load_access_token(created["tokens"]["access_token"]))
    assert access is not None
    assert access.claims["agent_id"]
    assert access.claims["connection_mode"] == "all"
