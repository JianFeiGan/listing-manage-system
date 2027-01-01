import json
import logging
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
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
async def test_strips_forged_internal_token_header(client, valid_token, upstream) -> None:
    r = await client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {valid_token}",
            "X-Internal-Token": "forged",
        },
    )
    assert r.status_code == 200
    assert "X-Internal-Token" not in upstream.last_headers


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


@pytest.mark.asyncio
async def test_trace_context_propagated_to_upstream_and_client(
    client, valid_token, upstream
) -> None:
    trace_id = "abc123def456" + "0" * 20  # 32 位 hex
    r = await client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {valid_token}",
            "traceparent": f"00-{trace_id}-0123456789abcdef-01",
            "X-Trace-Id": "spoofed-x-trace-id",
        },
    )
    assert r.status_code == 200
    # 网关从 traceparent 提取 trace_id，覆盖客户端伪造的 X-Trace-Id 并生成自己的 span
    assert upstream.last_headers["X-Trace-Id"] == trace_id
    assert upstream.last_headers["traceparent"].startswith(f"00-{trace_id}-")
    assert upstream.last_headers["traceparent"] != f"00-{trace_id}-0123456789abcdef-01"
    assert r.headers["X-Trace-Id"] == trace_id


@pytest.mark.asyncio
async def test_x_trace_id_header_used_when_traceparent_absent(
    client, valid_token, upstream
) -> None:
    r = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {valid_token}", "X-Trace-Id": "client-trace-99"},
    )
    assert r.status_code == 200
    assert upstream.last_headers["X-Trace-Id"] == "client-trace-99"
    assert r.headers["X-Trace-Id"] == "client-trace-99"


@pytest.mark.asyncio
async def test_request_context_enriched_with_identity(client, valid_token, monkeypatch) -> None:
    from lms_shared.context import get_context

    claims = jwt.decode(valid_token, os.environ["JWT_SECRET"], algorithms=["HS256"])
    seen: dict[str, object] = {}
    original_request = httpx.AsyncClient.request

    async def fake_request(self, method, url, **kwargs):
        # 仅拦截发往上游的请求；转发上游时仍处于同一请求上下文
        if "identity.test" not in str(url):
            return await original_request(self, method, url, **kwargs)
        ctx = get_context()
        assert ctx is not None
        seen["tenant_id"] = ctx.tenant_id
        seen["user_id"] = ctx.user_id
        seen["trace_id"] = ctx.trace_id
        seen["request_id"] = ctx.request_id
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    r = await client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {valid_token}",
            "X-Request-Id": "req-ctx-1",
            "X-Trace-Id": "trace-ctx-1",
        },
    )

    assert r.status_code == 200
    assert str(seen["tenant_id"]) == claims["tenant_id"]
    assert str(seen["user_id"]) == claims["sub"]
    assert seen["request_id"] == "req-ctx-1"
    assert seen["trace_id"] == "trace-ctx-1"


def test_lifespan_configures_json_logging() -> None:
    from fastapi.testclient import TestClient
    from lms_gateway.main import app

    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
    handler = logging.getLogger().handlers[0]
    assert handler.formatter is not None
    assert handler.formatter.__class__.__name__ == "JsonFormatter"
    assert getattr(handler.formatter, "service_name", None) == "gateway"


@pytest.mark.asyncio
async def test_anonymous_rate_limit_keys_by_x_real_ip(client, upstream, monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1")
    body = {"email": "boss@acme.test", "password": "secret"}
    first = await client.post(
        "/api/v1/auth/login", json=body, headers={"X-Real-IP": "203.0.113.1"}
    )
    other_ip = await client.post(
        "/api/v1/auth/login", json=body, headers={"X-Real-IP": "203.0.113.2"}
    )
    limited = await client.post(
        "/api/v1/auth/login", json=body, headers={"X-Real-IP": "203.0.113.1"}
    )
    assert first.status_code == 200
    assert other_ip.status_code == 200
    assert limited.status_code == 429


@pytest.mark.asyncio
async def test_admin_tokens_for_different_admins_have_separate_buckets(
    client, upstream, monkeypatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1")
    now = datetime.now(UTC)

    def admin_token() -> str:
        return jwt.encode(
            {
                "sub": str(uuid4()),
                "scope": "platform",
                "type": "access",
                "iat": now,
                "exp": now + timedelta(minutes=5),
            },
            os.environ["JWT_SECRET"],
            algorithm="HS256",
        )

    token_a, token_b = admin_token(), admin_token()

    def hdr(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "X-Real-IP": "203.0.113.1"}

    path = "/api/v1/platform/tenants"
    assert (await client.get(path, headers=hdr(token_a))).status_code == 200
    assert (await client.get(path, headers=hdr(token_b))).status_code == 200
    assert (await client.get(path, headers=hdr(token_a))).status_code == 429
