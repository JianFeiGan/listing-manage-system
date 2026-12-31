from typing import Any

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_platform_admin_creates_tenant_then_admin_logs_in(
    client: AsyncClient, platform_token: str
) -> None:
    r = await client.post("/api/v1/platform/tenants",
                          headers={"Authorization": f"Bearer {platform_token}"},
                          json={"tenant_name": "Acme", "tenant_slug": "acme",
                                "admin_email": "boss@acme.test",
                                "admin_password": "secret123",
                                "admin_name": "Boss"})
    assert r.status_code == 201
    r = await client.post("/api/v1/auth/login", json={
        "email": "boss@acme.test", "password": "secret123",
        "tenant_slug": "acme"})
    assert r.status_code == 200
    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {r.json()['access_token']}"},
    )
    assert me.status_code == 200
    assert "tenant_admin" in me.json()["roles"]


@pytest.mark.asyncio
async def test_tenant_creation_requires_platform_token(
    client: AsyncClient, tenant_admin_token: str
) -> None:
    r = await client.post("/api/v1/platform/tenants",
                          headers={"Authorization": f"Bearer {tenant_admin_token}"},
                          json={"tenant_name": "X", "tenant_slug": "x",
                                "admin_email": "a@x.test",
                                "admin_password": "secret123",
                                "admin_name": "A"})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_duplicate_tenant_slug_returns_409(
    client: AsyncClient, platform_token: str
) -> None:
    body: dict[str, Any] = {
        "tenant_name": "Acme", "tenant_slug": "acme",
        "admin_email": "boss@acme.test",
        "admin_password": "secret123", "admin_name": "Boss",
    }
    headers = {"Authorization": f"Bearer {platform_token}"}
    created = await client.post("/api/v1/platform/tenants",
                                headers=headers, json=body)
    assert created.status_code == 201
    r = await client.post("/api/v1/platform/tenants", headers=headers,
                          json={**body, "admin_email": "b@acme.test"})
    assert r.status_code == 409
