from __future__ import annotations

import os
from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

import httpx
import pytest
import respx
from httpx import AsyncClient
from lms_shared.db import set_tenant
from lms_shared.errors import NotFoundError
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PRODUCT_RESOLVE_URL = "http://product.test/internal/skus/resolve"


async def _create_warehouse(
    client: AsyncClient,
    auth: dict[str, str],
    *,
    name: str = "主仓",
    type_: str = "self",
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/warehouses", json={"name": name, "type": type_}, headers=auth
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _adjust(
    client: AsyncClient,
    auth: dict[str, str],
    *,
    warehouse_id: str,
    sku_id: UUID,
    change_type: str,
    qty: int,
    expect: int = 200,
    reason: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "warehouse_id": warehouse_id,
        "sku_id": str(sku_id),
        "change_type": change_type,
        "qty": qty,
    }
    if reason is not None:
        payload["reason"] = reason
    resp = await client.post("/api/v1/inventory-adjustments", json=payload, headers=auth)
    assert resp.status_code == expect, resp.text
    return dict(resp.json())


async def test_warehouse_crud_and_cross_tenant_404(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)

    created = await client.post(
        "/api/v1/warehouses", json={"name": "华东仓", "type": "self"}, headers=auth_a
    )
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "华东仓"
    assert body["type"] == "self"
    assert body["status"] == "active"
    warehouse_id = body["id"]

    duplicate = await client.post(
        "/api/v1/warehouses", json={"name": "华东仓", "type": "third_party"}, headers=auth_a
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"

    platform_wh = await client.post(
        "/api/v1/warehouses", json={"name": "平台仓", "type": "platform"}, headers=auth_a
    )
    assert platform_wh.status_code == 201

    listed = await client.get("/api/v1/warehouses", headers=auth_a)
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    assert data["page"] == 1 and data["page_size"] == 20

    patched = await client.patch(
        f"/api/v1/warehouses/{warehouse_id}",
        json={"name": "华东仓-改", "type": "third_party", "status": "disabled"},
        headers=auth_a,
    )
    assert patched.status_code == 200
    patched_body = patched.json()
    assert patched_body["name"] == "华东仓-改"
    assert patched_body["type"] == "third_party"
    assert patched_body["status"] == "disabled"

    # 跨租户：B 租户看不到也改不了 A 的仓库，一律 404
    listed_b = await client.get("/api/v1/warehouses", headers=auth_b)
    assert listed_b.status_code == 200
    assert listed_b.json()["total"] == 0
    cross = await client.patch(
        f"/api/v1/warehouses/{warehouse_id}", json={"name": "越权改名"}, headers=auth_b
    )
    assert cross.status_code == 404
    assert cross.json()["code"] == "NOT_FOUND"
    missing = await client.patch(
        f"/api/v1/warehouses/{uuid4()}", json={"name": "不存在"}, headers=auth_a
    )
    assert missing.status_code == 404


async def test_inbound_outbound_update_balance_and_append_ledger_with_outbox(
    client: AsyncClient,
    make_auth: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    warehouse = await _create_warehouse(client, auth, name="主仓")
    sku_id = uuid4()

    inbound = await _adjust(
        client,
        auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="inbound",
        qty=100,
        reason="期初入库",
    )
    assert inbound["on_hand"] == 100
    assert inbound["available"] == 100

    outbound = await _adjust(
        client,
        auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="outbound",
        qty=30,
    )
    assert outbound["on_hand"] == 70
    assert outbound["available"] == 70
    assert outbound["id"] == inbound["id"]

    ledger = await client.get("/api/v1/inventory-ledger", headers=auth)
    assert ledger.status_code == 200
    items = ledger.json()["items"]
    assert len(items) == 2
    assert all(item["before_qty"] + item["qty_delta"] == item["after_qty"] for item in items)
    assert sum(item["qty_delta"] for item in items) == 70
    # 按 occurred_at desc：最新一条是出库 -30
    assert items[0]["change_type"] == "outbound"
    assert items[0]["qty_delta"] == -30
    assert items[0]["before_qty"] == 100 and items[0]["after_qty"] == 70
    assert items[1]["change_type"] == "inbound"
    assert items[1]["qty_delta"] == 100

    async with session_factory() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT event_type, payload, published_at FROM shared.outbox "
                    "WHERE aggregate_type = 'InventoryBalance' ORDER BY occurred_at"
                )
            )
        ).all()
    assert len(rows) == 2
    assert all(row.event_type == "inventory.balance.changed" for row in rows)
    assert all(row.published_at is None for row in rows)
    assert rows[0].payload["delta"] == 100
    assert rows[0].payload["on_hand"] == 100
    assert rows[1].payload["delta"] == -30
    assert rows[1].payload["on_hand"] == 70
    assert rows[1].payload["available"] == 70
    assert rows[1].payload["sku_id"] == str(sku_id)
    assert rows[1].payload["warehouse_id"] == warehouse["id"]


async def test_outbound_insufficient_stock_409_keeps_balance_and_ledger(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    warehouse = await _create_warehouse(client, auth, name="主仓")
    sku_id = uuid4()

    await _adjust(
        client, auth, warehouse_id=warehouse["id"], sku_id=sku_id, change_type="inbound", qty=10
    )
    failed = await _adjust(
        client,
        auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="outbound",
        qty=11,
        expect=409,
    )
    assert failed["code"] == "CONFLICT"
    assert failed["message"] == "库存不足"

    balances = await client.get(
        "/api/v1/inventory-balances",
        params={"warehouse_id": warehouse["id"], "sku_id": str(sku_id)},
        headers=auth,
    )
    assert balances.status_code == 200
    data = balances.json()
    assert data["total"] == 1
    assert data["items"][0]["on_hand"] == 10
    assert data["items"][0]["available"] == 10

    ledger = await client.get("/api/v1/inventory-ledger", headers=auth)
    assert ledger.status_code == 200
    assert ledger.json()["total"] == 1


async def test_inventory_ledger_is_append_only_for_app_user(
    client: AsyncClient,
    make_auth: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    warehouse = await _create_warehouse(client, auth, name="账本仓")
    sku_id = uuid4()
    await _adjust(
        client, auth, warehouse_id=warehouse["id"], sku_id=sku_id, change_type="inbound", qty=5
    )

    async with session_factory() as s:
        await set_tenant(s, tenant_id)
        with pytest.raises(ProgrammingError):
            await s.execute(text("UPDATE supply.inventory_ledger SET qty_delta = 999"))
        await s.rollback()

    async with session_factory() as s:
        await set_tenant(s, tenant_id)
        with pytest.raises(ProgrammingError):
            await s.execute(text("DELETE FROM supply.inventory_ledger"))
        await s.rollback()

    async with session_factory() as s:
        await set_tenant(s, tenant_id)
        rows = (
            await s.execute(
                text("SELECT qty_delta, before_qty, after_qty FROM supply.inventory_ledger")
            )
        ).all()
    assert len(rows) == 1
    assert tuple(rows[0]) == (5, 0, 5)


async def test_ledger_pagination_and_filters(client: AsyncClient, make_auth: Any) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    w1 = await _create_warehouse(client, auth, name="一号仓")
    w2 = await _create_warehouse(client, auth, name="二号仓")
    sku1, sku2 = uuid4(), uuid4()

    await _adjust(client, auth, warehouse_id=w1["id"], sku_id=sku1, change_type="inbound", qty=10)
    await _adjust(client, auth, warehouse_id=w1["id"], sku_id=sku1, change_type="inbound", qty=5)
    await _adjust(client, auth, warehouse_id=w1["id"], sku_id=sku1, change_type="outbound", qty=3)
    await _adjust(client, auth, warehouse_id=w1["id"], sku_id=sku2, change_type="inbound", qty=7)
    await _adjust(client, auth, warehouse_id=w2["id"], sku_id=sku1, change_type="inbound", qty=20)

    page1 = await client.get(
        "/api/v1/inventory-ledger", params={"page": 1, "page_size": 2}, headers=auth
    )
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total"] == 5
    assert p1["page"] == 1 and p1["page_size"] == 2
    assert len(p1["items"]) == 2

    page2 = (await client.get(
        "/api/v1/inventory-ledger", params={"page": 2, "page_size": 2}, headers=auth
    )).json()
    assert len(page2["items"]) == 2
    page3 = (await client.get(
        "/api/v1/inventory-ledger", params={"page": 3, "page_size": 2}, headers=auth
    )).json()
    assert len(page3["items"]) == 1
    page4 = (await client.get(
        "/api/v1/inventory-ledger", params={"page": 4, "page_size": 2}, headers=auth
    )).json()
    assert page4["total"] == 5 and page4["items"] == []

    all_items = (await client.get(
        "/api/v1/inventory-ledger", params={"page_size": 50}, headers=auth
    )).json()["items"]
    occurred = [item["occurred_at"] for item in all_items]
    assert occurred == sorted(occurred, reverse=True)
    assert all_items[0]["warehouse_id"] == w2["id"]
    assert all_items[1]["sku_id"] == str(sku2)
    assert all_items[2]["change_type"] == "outbound"

    by_w1 = (await client.get(
        "/api/v1/inventory-ledger", params={"warehouse_id": w1["id"]}, headers=auth
    )).json()
    assert by_w1["total"] == 4

    by_w1_sku1 = (await client.get(
        "/api/v1/inventory-ledger",
        params={"warehouse_id": w1["id"], "sku_id": str(sku1)},
        headers=auth,
    )).json()
    assert by_w1_sku1["total"] == 3

    only_out = (await client.get(
        "/api/v1/inventory-ledger",
        params={
            "warehouse_id": w1["id"],
            "sku_id": str(sku1),
            "change_type": "outbound",
        },
        headers=auth,
    )).json()
    assert only_out["total"] == 1
    assert only_out["items"][0]["qty_delta"] == -3
    assert only_out["items"][0]["before_qty"] == 15
    assert only_out["items"][0]["after_qty"] == 12


async def test_supply_write_permission_required_403(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    read_auth = make_auth(tenant_id, permissions=("supply:read",))
    write_auth = make_auth(tenant_id, permissions=("supply:write",))

    denied_create = await client.post(
        "/api/v1/warehouses", json={"name": "只读不能建", "type": "self"}, headers=read_auth
    )
    assert denied_create.status_code == 403
    assert denied_create.json()["code"] == "PERMISSION_DENIED"

    denied_adjust = await client.post(
        "/api/v1/inventory-adjustments",
        json={
            "warehouse_id": str(uuid4()),
            "sku_id": str(uuid4()),
            "change_type": "inbound",
            "qty": 1,
        },
        headers=read_auth,
    )
    assert denied_adjust.status_code == 403

    denied_put = await client.put(
        "/api/v1/inventory-balances/safety-stock",
        json={"warehouse_id": str(uuid4()), "sku_id": str(uuid4()), "safety_stock": 1},
        headers=read_auth,
    )
    assert denied_put.status_code == 403

    denied_list = await client.get("/api/v1/warehouses", headers=write_auth)
    assert denied_list.status_code == 403
    denied_ledger = await client.get("/api/v1/inventory-ledger", headers=write_auth)
    assert denied_ledger.status_code == 403

    unauthenticated = await client.get("/api/v1/warehouses")
    assert unauthenticated.status_code == 401


async def test_safety_stock_put_creates_balance_and_keeps_on_hand(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    warehouse = await _create_warehouse(client, auth, name="安全库存仓")
    sku_id = uuid4()

    created = await client.put(
        "/api/v1/inventory-balances/safety-stock",
        json={"warehouse_id": warehouse["id"], "sku_id": str(sku_id), "safety_stock": 15},
        headers=auth,
    )
    assert created.status_code == 200
    body = created.json()
    assert body["safety_stock"] == 15
    assert body["on_hand"] == 0 and body["available"] == 0

    adjusted = await _adjust(
        client, auth, warehouse_id=warehouse["id"], sku_id=sku_id, change_type="inbound", qty=20
    )
    assert adjusted["on_hand"] == 20 and adjusted["safety_stock"] == 15

    updated = await client.put(
        "/api/v1/inventory-balances/safety-stock",
        json={"warehouse_id": warehouse["id"], "sku_id": str(sku_id), "safety_stock": 8},
        headers=auth,
    )
    assert updated.status_code == 200
    body2 = updated.json()
    assert body2["id"] == body["id"]
    assert body2["safety_stock"] == 8
    assert body2["on_hand"] == 20 and body2["available"] == 20

    listed = await client.get(
        "/api/v1/inventory-balances",
        params={"warehouse_id": warehouse["id"], "sku_id": str(sku_id)},
        headers=auth,
    )
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 1
    assert data["items"][0]["safety_stock"] == 8
    assert data["page"] == 1 and data["page_size"] == 20

    missing_wh = await client.put(
        "/api/v1/inventory-balances/safety-stock",
        json={"warehouse_id": str(uuid4()), "sku_id": str(sku_id), "safety_stock": 1},
        headers=auth,
    )
    assert missing_wh.status_code == 404
    negative = await client.put(
        "/api/v1/inventory-balances/safety-stock",
        json={"warehouse_id": warehouse["id"], "sku_id": str(sku_id), "safety_stock": -1},
        headers=auth,
    )
    assert negative.status_code == 422


async def test_manual_adjust_positive_negative_and_validation(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    other_auth = make_auth(uuid4())
    warehouse = await _create_warehouse(client, auth, name="调整仓")
    sku_id = uuid4()

    added = await _adjust(
        client,
        auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="manual_adjust",
        qty=5,
    )
    assert added["on_hand"] == 5 and added["available"] == 5

    removed = await _adjust(
        client,
        auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="manual_adjust",
        qty=-5,
    )
    assert removed["on_hand"] == 0 and removed["available"] == 0

    insufficient = await _adjust(
        client,
        auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="manual_adjust",
        qty=-1,
        expect=409,
    )
    assert insufficient["code"] == "CONFLICT"

    # 跨租户仓库视为不存在
    cross = await _adjust(
        client,
        other_auth,
        warehouse_id=warehouse["id"],
        sku_id=sku_id,
        change_type="inbound",
        qty=1,
        expect=404,
    )
    assert cross["code"] == "NOT_FOUND"
    missing_wh = await _adjust(
        client,
        auth,
        warehouse_id=str(uuid4()),
        sku_id=sku_id,
        change_type="inbound",
        qty=1,
        expect=404,
    )
    assert missing_wh["code"] == "NOT_FOUND"

    for change_type, qty in (("inbound", 0), ("outbound", -2), ("manual_adjust", 0)):
        resp = await client.post(
            "/api/v1/inventory-adjustments",
            json={
                "warehouse_id": warehouse["id"],
                "sku_id": str(sku_id),
                "change_type": change_type,
                "qty": qty,
            },
            headers=auth,
        )
        assert resp.status_code == 422, (change_type, qty)

    # 上述失败请求均不应产生流水
    ledger = await client.get("/api/v1/inventory-ledger", headers=auth)
    assert ledger.json()["total"] == 2


async def test_resolve_skus_and_ensure_ids_raise_not_found_when_missing(
    mock_sku_resolve: Any,
) -> None:
    from lms_supply.clients import ensure_sku_ids_exist, resolve_skus, resolve_skus_batch

    tenant_id = uuid4()
    preset_id = uuid4()
    mock_sku_resolve.code_map["SKU-A"] = preset_id
    mock_sku_resolve.missing_codes.add("NOPE")

    found, missing = await resolve_skus_batch(["SKU-A", "SKU-B", "NOPE"], tenant_id=tenant_id)
    assert found["SKU-A"] == preset_id
    assert found["SKU-B"] == uuid5(NAMESPACE_DNS, f"{tenant_id}:SKU-B")
    assert missing == ["NOPE"]

    with pytest.raises(NotFoundError, match="SKU 不存在: NOPE"):
        await resolve_skus(["SKU-A", "NOPE"], tenant_id=tenant_id)
    assert await resolve_skus(["SKU-A"], tenant_id=tenant_id) == {"SKU-A": preset_id}

    await ensure_sku_ids_exist([], tenant_id=tenant_id)
    assert mock_sku_resolve.calls == 3  # 空列表不发请求

    sku_id = uuid4()
    await ensure_sku_ids_exist([sku_id], tenant_id=tenant_id)
    missing_id = str(uuid4())
    mock_sku_resolve.missing_ids.add(missing_id)
    with pytest.raises(NotFoundError, match=f"SKU 不存在: {missing_id}"):
        await ensure_sku_ids_exist([sku_id, UUID(missing_id)], tenant_id=tenant_id)


async def test_resolve_skus_batch_chunks_over_500_codes(mock_sku_resolve: Any) -> None:
    """501 个 distinct code 分为两次串行解析（每批 ≤500）并合并结果。"""
    from lms_supply.clients import resolve_skus_batch

    tenant_id = uuid4()
    codes = [f"SKU-{i:04d}" for i in range(501)]
    found, missing = await resolve_skus_batch(codes, tenant_id=tenant_id)
    assert mock_sku_resolve.calls == 2
    assert mock_sku_resolve.batch_sizes == [500, 1]
    assert len(found) == 501
    assert set(found) == set(codes)
    assert found["SKU-0500"] == uuid5(NAMESPACE_DNS, f"{tenant_id}:SKU-0500")
    assert missing == []

    # 第二批出现缺失 code：missing_codes 跨批次合并返回，不抛错
    mock_sku_resolve.batch_sizes.clear()
    mock_sku_resolve.missing_codes.add("SKU-0500")
    found, missing = await resolve_skus_batch(codes, tenant_id=tenant_id)
    assert mock_sku_resolve.batch_sizes == [500, 1]
    assert len(found) == 500
    assert missing == ["SKU-0500"]


async def test_ensure_sku_ids_exist_chunks_over_500_ids(mock_sku_resolve: Any) -> None:
    """501 个 id 分为两次串行校验（每批 ≤500）；第二批缺失仍抛 404。"""
    from lms_supply.clients import ensure_sku_ids_exist

    tenant_id = uuid4()
    sku_ids = [uuid4() for _ in range(501)]
    await ensure_sku_ids_exist(sku_ids, tenant_id=tenant_id)
    assert mock_sku_resolve.calls == 2
    assert mock_sku_resolve.batch_sizes == [500, 1]

    missing_id = str(sku_ids[500])
    mock_sku_resolve.missing_ids.add(missing_id)
    mock_sku_resolve.batch_sizes.clear()
    with pytest.raises(NotFoundError, match=f"SKU 不存在: {missing_id}"):
        await ensure_sku_ids_exist(sku_ids, tenant_id=tenant_id)
    assert mock_sku_resolve.calls == 4
    assert mock_sku_resolve.batch_sizes == [500, 1]


async def test_clients_send_internal_token_and_map_upstream_errors(
    migrated_db: str,
) -> None:
    from lms_supply.clients import ensure_sku_ids_exist, resolve_skus, resolve_skus_batch
    from lms_supply.errors import SupplyUpstreamError

    tenant_id = uuid4()
    captured: dict[str, str | None] = {}

    def _ok(request: httpx.Request) -> httpx.Response:
        captured["token"] = request.headers.get("X-Internal-Token")
        captured["tenant"] = request.headers.get("X-Tenant-Id")
        return httpx.Response(
            200, json={"items": [], "missing_codes": [], "missing_ids": []}
        )

    with respx.mock(assert_all_called=False) as mock:
        mock.post(PRODUCT_RESOLVE_URL).mock(side_effect=_ok)
        assert await resolve_skus_batch([], tenant_id=tenant_id) == ({}, [])
    assert captured["token"] == os.environ["INTERNAL_API_TOKEN"]
    assert captured["tenant"] == str(tenant_id)

    for status, message in ((500, "商品服务不可用"), (401, "商品服务内部接口返回 401")):
        with respx.mock(assert_all_called=False) as mock:
            mock.post(PRODUCT_RESOLVE_URL).mock(return_value=httpx.Response(status))
            with pytest.raises(SupplyUpstreamError) as exc_info:
                await resolve_skus(["SKU-X"], tenant_id=tenant_id)
        assert exc_info.value.message == message
        assert exc_info.value.code == "UPSTREAM_ERROR"
        assert exc_info.value.status_code == 502

    with respx.mock(assert_all_called=False) as mock:
        mock.post(PRODUCT_RESOLVE_URL).mock(side_effect=httpx.ConnectError("network down"))
        with pytest.raises(SupplyUpstreamError) as exc_info:
            await ensure_sku_ids_exist([uuid4()], tenant_id=tenant_id)
        assert exc_info.value.message == "商品服务不可用"
