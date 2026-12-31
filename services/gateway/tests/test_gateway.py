import json
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest


@pytest.mark.asyncio
async def test_missing_token_returns_401(client) -> None:
    r = await client.get("/api/v1/auth/me")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_expired_token_returns_401(client, expired_token) -> None:
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_valid_token_forwards_tenant_headers(client, valid_token, upstream) -> None:
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
    assert r.status_code == 200
    assert upstream.last_headers["X-Tenant-Id"]
    assert upstream.last_headers["X-User-Id"]


@pytest.mark.asyncio
async def test_rate_limit_returns_429(client, valid_token) -> None:
    for _ in range(101):
        r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
    assert r.status_code == 429


@pytest.mark.asyncio
async def test_bad_signature_returns_401(client) -> None:
    forged = jwt.encode(
        {
            "sub": "00000000-0000-0000-0000-000000000001",
            "tenant_id": "00000000-0000-0000-0000-000000000002",
            "type": "access",
        },
        "wrong-secret-0123456789abcdef0123456789",
        algorithm="HS256",
    )
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_strips_spoofed_headers_and_injects_token_identity(
    client, valid_token, upstream
) -> None:
    claims = jwt.decode(valid_token, os.environ["JWT_SECRET"], algorithms=["HS256"])
    r = await client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {valid_token}",
            "X-User-Id": "spoofed-user",
            "X-Tenant-Id": "spoofed-tenant",
            "X-platform-Admin-Id": "spoofed-admin",
            "X-Request-Id": "req-123",
        },
    )
    assert r.status_code == 200
    assert upstream.last_headers["X-User-Id"] == claims["sub"]
    assert upstream.last_headers["X-Tenant-Id"] == claims["tenant_id"]
    assert "X-platform-Admin-Id" not in upstream.last_headers
    assert upstream.last_headers["X-Request-Id"] == "req-123"


@pytest.mark.asyncio
async def test_missing_request_id_is_generated(client, valid_token, upstream) -> None:
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
    assert r.status_code == 200
    assert UUID(upstream.last_headers["X-Request-Id"])


@pytest.mark.asyncio
async def test_platform_token_injects_platform_admin_header(
    client, platform_token, upstream
) -> None:
    claims = jwt.decode(platform_token, os.environ["JWT_SECRET"], algorithms=["HS256"])
    r = await client.get(
        "/api/v1/platform/tenants",
        headers={
            "Authorization": f"Bearer {platform_token}",
            "X-User-Id": "spoofed-user",
            "X-Tenant-Id": "spoofed-tenant",
        },
    )
    assert r.status_code == 200
    assert upstream.last_headers["X-platform-Admin-Id"] == claims["sub"]
    assert "X-User-Id" not in upstream.last_headers
    assert "X-Tenant-Id" not in upstream.last_headers


@pytest.mark.asyncio
async def test_public_path_forwards_without_token(client, upstream) -> None:
    body = {"email": "boss@acme.test", "password": "secret"}
    r = await client.post("/api/v1/auth/login?next=1", json=body)
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert upstream.last_request.method == "POST"
    assert upstream.last_request.url.path == "/api/v1/auth/login"
    assert upstream.last_request.url.params["next"] == "1"
    assert json.loads(upstream.last_request.content) == body


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
async def test_health_endpoints_return_200(client, upstream, path) -> None:
    r = await client.get(path)
    assert r.status_code == 200
    assert upstream.call_count == 0


@pytest.mark.asyncio
async def test_rate_limit_sets_retry_after(client, valid_token, upstream, monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    headers = {"Authorization": f"Bearer {valid_token}"}
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    r = await client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert upstream.call_count == 2

@pytest.mark.asyncio
async def test_refresh_token_returns_401(client, refresh_token) -> None:
    r = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_token}"}
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_access_token_without_tenant_id_returns_401(client) -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "type": "access",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
