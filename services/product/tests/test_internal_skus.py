from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]

INTERNAL_TOKEN_HEADERS = {"X-Internal-Token": "test-internal-token"}


async def _create_sku(
    client: AsyncClient, headers: dict[str, str], *, spu_code: str, sku_code: str
) -> dict[str, Any]:
    spu = await client.post(
        "/api/v1/spus", json={"code": spu_code, "name": spu_code}, headers=headers
    )
    assert spu.status_code == 201, spu.text
    sku = await client.post(
        f"/api/v1/spus/{spu.json()['id']}/skus", json={"code": sku_code}, headers=headers
    )
    assert sku.status_code == 201, sku.text
    result: dict[str, Any] = sku.json()
    return result


async def test_internal_resolve_skus_requires_token_and_tenant(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    await _create_sku(client, make_auth(tenant_b), spu_code="SPU-B", sku_code="SKU-B")
    body = {"codes": ["SKU-B"]}

    # 无令牌 / 错误令牌 → 401
    r = await client.post(
        "/internal/skus/resolve", json=body, headers={"X-Tenant-Id": str(tenant_a)}
    )
    assert r.status_code == 401
    r = await client.post(
        "/internal/skus/resolve",
        json=body,
        headers={"X-Internal-Token": "wrong", "X-Tenant-Id": str(tenant_a)},
    )
    assert r.status_code == 401

    # 缺失或非合法 UUID 的 X-Tenant-Id → 422
    r = await client.post("/internal/skus/resolve", json=body, headers=INTERNAL_TOKEN_HEADERS)
    assert r.status_code == 422
    r = await client.post(
        "/internal/skus/resolve",
        json=body,
        headers={**INTERNAL_TOKEN_HEADERS, "X-Tenant-Id": "not-a-uuid"},
    )
    assert r.status_code == 422

    # 跨租户 SKU 视为缺失
    r = await client.post(
        "/internal/skus/resolve",
        json=body,
        headers={**INTERNAL_TOKEN_HEADERS, "X-Tenant-Id": str(tenant_a)},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["items"] == []
    assert data["missing_codes"] == ["SKU-B"]
    assert data["missing_ids"] == []


async def test_internal_resolve_skus_returns_items_and_missing(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tenant_id = uuid4()
    h = make_auth(tenant_id)
    sku1 = await _create_sku(client, h, spu_code="SPU-1", sku_code="SKU-1")
    sku2 = await _create_sku(client, h, spu_code="SPU-2", sku_code="SKU-2")
    headers = {**INTERNAL_TOKEN_HEADERS, "X-Tenant-Id": str(tenant_id)}

    r = await client.post(
        "/internal/skus/resolve",
        json={"codes": ["SKU-1", "SKU-2", "NOPE", "NOPE"]},
        headers=headers,
    )
    assert r.status_code == 200
    data = r.json()
    assert len(data["items"]) == 2
    assert {item["code"] for item in data["items"]} == {"SKU-1", "SKU-2"}
    assert {item["id"] for item in data["items"]} == {sku1["id"], sku2["id"]}
    assert all(item["status"] == "draft" for item in data["items"])
    assert data["missing_codes"] == ["NOPE"]
    assert data["missing_ids"] == []

    random_id = str(uuid4())
    r = await client.post(
        "/internal/skus/resolve",
        json={"ids": [sku1["id"], random_id]},
        headers=headers,
    )
    assert r.status_code == 200
    data = r.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["id"] == sku1["id"]
    assert data["items"][0]["code"] == "SKU-1"
    assert data["missing_codes"] == []
    assert data["missing_ids"] == [random_id]

    # 两者都传取并集
    r = await client.post(
        "/internal/skus/resolve",
        json={"codes": ["SKU-2"], "ids": [sku1["id"]]},
        headers=headers,
    )
    assert r.status_code == 200
    assert {item["code"] for item in r.json()["items"]} == {"SKU-1", "SKU-2"}
    assert r.json()["missing_codes"] == []
    assert r.json()["missing_ids"] == []

    # 空请求与超限 → 422
    r = await client.post("/internal/skus/resolve", json={}, headers=headers)
    assert r.status_code == 422
    r = await client.post(
        "/internal/skus/resolve",
        json={"codes": [f"C{i}" for i in range(501)]},
        headers=headers,
    )
    assert r.status_code == 422


async def test_internal_resolve_skus_rejects_blank_token_config(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INTERNAL_API_TOKEN 配成空串时视同未配置：空值头也不能通过（无 fail-open）。"""
    monkeypatch.setenv("INTERNAL_API_TOKEN", "")
    r = await client.post(
        "/internal/skus/resolve",
        json={"codes": ["ANY"]},
        headers={"X-Internal-Token": "", "X-Tenant-Id": str(uuid4())},
    )
    assert r.status_code == 401
    # 非 ASCII 令牌同样 401（不得因 compare_digest 抛 TypeError 变 500）；
    # httpx 的 str 头值仅支持 ASCII，用 latin-1 字节发送 "é-token"
    monkeypatch.setenv("INTERNAL_API_TOKEN", "test-internal-token")
    r = await client.post(
        "/internal/skus/resolve",
        json={"codes": ["ANY"]},
        headers={"X-Internal-Token": b"\xe9-token", "X-Tenant-Id": str(uuid4())},
    )
    assert r.status_code == 401
