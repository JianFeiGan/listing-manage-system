from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

from httpx import AsyncClient


async def _create_supplier(
    client: AsyncClient, auth: dict[str, str], **overrides: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {"name": "华南电子"}
    payload.update(overrides)
    resp = await client.post("/api/v1/suppliers", json=payload, headers=auth)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _create_offer(
    client: AsyncClient, auth: dict[str, str], **overrides: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "supplier_id": overrides.pop("supplier_id"),
        "sku_id": overrides.pop("sku_id", str(uuid4())),
        "price": "12.50",
        "currency": "CNY",
    }
    payload.update(overrides)
    resp = await client.post("/api/v1/sourcing-offers", json=payload, headers=auth)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def test_supplier_crud_duplicate_409_and_tenant_isolation(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)

    created = await client.post(
        "/api/v1/suppliers",
        json={
            "name": "华南电子",
            "contact": {"phone": "王采购"},
            "qualifications": {"iso9001": True},
            "rating": "4.5",
            "status": "active",
        },
        headers=auth_a,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    supplier_id = body["id"]
    assert body["name"] == "华南电子"
    assert body["contact"] == {"phone": "王采购"}
    assert body["qualifications"] == {"iso9001": True}
    assert Decimal(body["rating"]) == Decimal("4.5")
    assert body["status"] == "active"

    # 同租户重名 409
    duplicate = await client.post(
        "/api/v1/suppliers", json={"name": "华南电子"}, headers=auth_a
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"

    # 另一供应商走默认值
    second = await _create_supplier(client, auth_a, name="华东文具")
    assert second["status"] == "active"
    assert Decimal(second["rating"]) == Decimal("0")
    assert second["contact"] == {}
    assert second["qualifications"] == {}

    # 列表与关键字/状态筛选、分页
    listed = await client.get("/api/v1/suppliers", headers=auth_a)
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    assert data["page"] == 1 and data["page_size"] == 20

    paged = await client.get(
        "/api/v1/suppliers", params={"page": 2, "page_size": 1}, headers=auth_a
    )
    assert paged.status_code == 200
    assert paged.json()["total"] == 2
    assert len(paged.json()["items"]) == 1
    assert paged.json()["page"] == 2 and paged.json()["page_size"] == 1

    by_keyword = await client.get(
        "/api/v1/suppliers", params={"keyword": "华南"}, headers=auth_a
    )
    assert by_keyword.status_code == 200
    assert by_keyword.json()["total"] == 1
    assert by_keyword.json()["items"][0]["id"] == supplier_id

    by_status = await client.get(
        "/api/v1/suppliers", params={"status": "disabled"}, headers=auth_a
    )
    assert by_status.status_code == 200
    assert by_status.json()["total"] == 0

    # PATCH 更新
    patched = await client.patch(
        f"/api/v1/suppliers/{supplier_id}",
        json={
            "name": "华南电子-改",
            "rating": "3.5",
            "status": "disabled",
            "contact": {"email": "sales@example.com"},
        },
        headers=auth_a,
    )
    assert patched.status_code == 200, patched.text
    patched_body = patched.json()
    assert patched_body["name"] == "华南电子-改"
    assert Decimal(patched_body["rating"]) == Decimal("3.5")
    assert patched_body["status"] == "disabled"
    assert patched_body["contact"] == {"email": "sales@example.com"}

    # 改名撞车 409
    name_conflict = await client.patch(
        f"/api/v1/suppliers/{supplier_id}", json={"name": "华东文具"}, headers=auth_a
    )
    assert name_conflict.status_code == 409
    assert name_conflict.json()["code"] == "CONFLICT"

    disabled = await client.get(
        "/api/v1/suppliers", params={"status": "disabled"}, headers=auth_a
    )
    assert disabled.json()["total"] == 1
    assert disabled.json()["items"][0]["id"] == supplier_id

    # 详情
    detail = await client.get(f"/api/v1/suppliers/{supplier_id}", headers=auth_a)
    assert detail.status_code == 200
    assert detail.json()["name"] == "华南电子-改"

    # 跨租户：B 租户看不到、读不到、改不了 A 的供应商
    listed_b = await client.get("/api/v1/suppliers", headers=auth_b)
    assert listed_b.status_code == 200
    assert listed_b.json()["total"] == 0

    cross_get = await client.get(f"/api/v1/suppliers/{supplier_id}", headers=auth_b)
    assert cross_get.status_code == 404
    assert cross_get.json()["code"] == "NOT_FOUND"

    cross_patch = await client.patch(
        f"/api/v1/suppliers/{supplier_id}", json={"name": "越权改名"}, headers=auth_b
    )
    assert cross_patch.status_code == 404

    missing = await client.get(f"/api/v1/suppliers/{uuid4()}", headers=auth_a)
    assert missing.status_code == 404


async def test_supplier_rating_bounds_422(client: AsyncClient, make_auth: Any) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)

    too_high = await client.post(
        "/api/v1/suppliers", json={"name": "超界评分", "rating": "5.1"}, headers=auth
    )
    assert too_high.status_code == 422

    too_low = await client.post(
        "/api/v1/suppliers", json={"name": "负评分", "rating": "-0.1"}, headers=auth
    )
    assert too_low.status_code == 422

    boundary_high = await client.post(
        "/api/v1/suppliers", json={"name": "满分", "rating": "5"}, headers=auth
    )
    assert boundary_high.status_code == 201
    assert Decimal(boundary_high.json()["rating"]) == Decimal("5")

    boundary_low = await client.post(
        "/api/v1/suppliers", json={"name": "零分", "rating": "0"}, headers=auth
    )
    assert boundary_low.status_code == 201

    empty_name = await client.post("/api/v1/suppliers", json={"name": ""}, headers=auth)
    assert empty_name.status_code == 422

    long_name = await client.post(
        "/api/v1/suppliers", json={"name": "x" * 201}, headers=auth
    )
    assert long_name.status_code == 422

    # PATCH 显式传 name: null / "" 一律 422，且原名称保持不变
    created = await _create_supplier(client, auth, name="校验供应商")
    supplier_id = created["id"]
    for bad_name in (None, ""):
        resp = await client.patch(
            f"/api/v1/suppliers/{supplier_id}", json={"name": bad_name}, headers=auth
        )
        assert resp.status_code == 422

    bad_rating = await client.patch(
        f"/api/v1/suppliers/{supplier_id}", json={"rating": "5.5"}, headers=auth
    )
    assert bad_rating.status_code == 422

    detail = await client.get(f"/api/v1/suppliers/{supplier_id}", headers=auth)
    assert detail.json()["name"] == "校验供应商"


async def test_offer_crud_and_unique_per_supplier_sku_409(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)

    supplier_a = await _create_supplier(client, auth, name="供应商甲")
    supplier_b = await _create_supplier(client, auth, name="供应商乙")
    sku_id = str(uuid4())

    created = await client.post(
        "/api/v1/sourcing-offers",
        json={
            "supplier_id": supplier_a["id"],
            "sku_id": sku_id,
            "price": "12.50",
            "currency": "CNY",
        },
        headers=auth,
    )
    assert created.status_code == 201, created.text
    offer = created.json()
    assert offer["supplier_id"] == supplier_a["id"]
    assert offer["sku_id"] == sku_id
    assert Decimal(offer["price"]) == Decimal("12.50")
    assert offer["currency"] == "CNY"
    assert offer["moq"] == 1
    assert offer["lead_time_days"] == 0

    # 同 (supplier, sku) 重复报价 409
    duplicate = await client.post(
        "/api/v1/sourcing-offers",
        json={
            "supplier_id": supplier_a["id"],
            "sku_id": sku_id,
            "price": "13.00",
            "currency": "CNY",
        },
        headers=auth,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"

    # 同 SKU 换供应商允许
    other_supplier = await _create_offer(
        client, auth, supplier_id=supplier_b["id"], sku_id=sku_id
    )
    assert other_supplier["supplier_id"] == supplier_b["id"]

    # 列表与筛选
    listed = await client.get("/api/v1/sourcing-offers", headers=auth)
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    assert data["page"] == 1 and data["page_size"] == 20

    by_supplier = await client.get(
        "/api/v1/sourcing-offers",
        params={"supplier_id": supplier_a["id"]},
        headers=auth,
    )
    assert by_supplier.json()["total"] == 1
    assert by_supplier.json()["items"][0]["id"] == offer["id"]

    by_sku = await client.get(
        "/api/v1/sourcing-offers", params={"sku_id": sku_id}, headers=auth
    )
    assert by_sku.json()["total"] == 2

    both = await client.get(
        "/api/v1/sourcing-offers",
        params={"supplier_id": supplier_b["id"], "sku_id": sku_id},
        headers=auth,
    )
    assert both.json()["total"] == 1
    assert both.json()["items"][0]["id"] == other_supplier["id"]

    # PATCH 更新报价字段
    patched = await client.patch(
        f"/api/v1/sourcing-offers/{offer['id']}",
        json={"price": "11.0000", "currency": "USD", "moq": 100, "lead_time_days": 7},
        headers=auth,
    )
    assert patched.status_code == 200, patched.text
    patched_body = patched.json()
    assert Decimal(patched_body["price"]) == Decimal("11.0000")
    assert patched_body["currency"] == "USD"
    assert patched_body["moq"] == 100
    assert patched_body["lead_time_days"] == 7

    missing = await client.patch(
        f"/api/v1/sourcing-offers/{uuid4()}", json={"moq": 10}, headers=auth
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"


async def test_offer_for_other_tenant_supplier_404(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)

    supplier_a = await _create_supplier(client, auth_a, name="A 租户供应商")
    sku_id = str(uuid4())

    # B 租户不能引用 A 租户的供应商
    cross = await client.post(
        "/api/v1/sourcing-offers",
        json={
            "supplier_id": supplier_a["id"],
            "sku_id": sku_id,
            "price": "9.90",
            "currency": "CNY",
        },
        headers=auth_b,
    )
    assert cross.status_code == 404
    assert cross.json()["code"] == "NOT_FOUND"

    # 不存在的供应商 404
    missing_supplier = await client.post(
        "/api/v1/sourcing-offers",
        json={
            "supplier_id": str(uuid4()),
            "sku_id": sku_id,
            "price": "9.90",
            "currency": "CNY",
        },
        headers=auth_a,
    )
    assert missing_supplier.status_code == 404

    # A 的报价对 B 不可见也不可改
    offer = await _create_offer(client, auth_a, supplier_id=supplier_a["id"], sku_id=sku_id)

    listed_b = await client.get("/api/v1/sourcing-offers", headers=auth_b)
    assert listed_b.status_code == 200
    assert listed_b.json()["total"] == 0

    cross_patch = await client.patch(
        f"/api/v1/sourcing-offers/{offer['id']}", json={"moq": 5}, headers=auth_b
    )
    assert cross_patch.status_code == 404


async def test_offer_validation_422_and_permission_403(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _create_supplier(client, auth, name="校验供应商")
    offer = await _create_offer(client, auth, supplier_id=supplier["id"])

    invalid_payloads: list[dict[str, Any]] = [
        {
            "supplier_id": supplier["id"],
            "sku_id": str(uuid4()),
            "price": "-0.01",
            "currency": "CNY",
        },
        {
            "supplier_id": supplier["id"],
            "sku_id": str(uuid4()),
            "price": "10.00",
            "currency": "CN",
        },
        {
            "supplier_id": supplier["id"],
            "sku_id": str(uuid4()),
            "price": "10.00",
            "currency": "CNYY",
        },
        {
            "supplier_id": supplier["id"],
            "sku_id": str(uuid4()),
            "price": "10.00",
            "currency": "CNY",
            "moq": 0,
        },
        {
            "supplier_id": supplier["id"],
            "sku_id": str(uuid4()),
            "price": "10.00",
            "currency": "CNY",
            "lead_time_days": -1,
        },
    ]
    for payload in invalid_payloads:
        resp = await client.post("/api/v1/sourcing-offers", json=payload, headers=auth)
        assert resp.status_code == 422, payload

    for patch_payload in ({"moq": 0}, {"currency": "US"}, {"price": "-1"}):
        resp = await client.patch(
            f"/api/v1/sourcing-offers/{offer['id']}", json=patch_payload, headers=auth
        )
        assert resp.status_code == 422, patch_payload

    # 只有读权限：读接口可用，写接口一律 403
    read_only = make_auth(tenant_id, ("supply:read",))
    read_suppliers = await client.get("/api/v1/suppliers", headers=read_only)
    assert read_suppliers.status_code == 200
    read_detail = await client.get(
        f"/api/v1/suppliers/{supplier['id']}", headers=read_only
    )
    assert read_detail.status_code == 200
    read_offers = await client.get("/api/v1/sourcing-offers", headers=read_only)
    assert read_offers.status_code == 200

    forbidden_writes = [
        await client.post("/api/v1/suppliers", json={"name": "新供应商"}, headers=read_only),
        await client.patch(
            f"/api/v1/suppliers/{supplier['id']}", json={"name": "改名"}, headers=read_only
        ),
        await client.post(
            "/api/v1/sourcing-offers",
            json={
                "supplier_id": supplier["id"],
                "sku_id": str(uuid4()),
                "price": "1.00",
                "currency": "CNY",
            },
            headers=read_only,
        ),
        await client.patch(
            f"/api/v1/sourcing-offers/{offer['id']}", json={"moq": 2}, headers=read_only
        ),
    ]
    for resp in forbidden_writes:
        assert resp.status_code == 403
        assert resp.json()["code"] == "PERMISSION_DENIED"

    # 没有任何 supply 权限：读接口也 403
    no_perm = make_auth(tenant_id, ("product:read",))
    no_perm_list = await client.get("/api/v1/suppliers", headers=no_perm)
    assert no_perm_list.status_code == 403
    no_perm_detail = await client.get(
        f"/api/v1/suppliers/{supplier['id']}", headers=no_perm
    )
    assert no_perm_detail.status_code == 403
    no_perm_offers = await client.get("/api/v1/sourcing-offers", headers=no_perm)
    assert no_perm_offers.status_code == 403
