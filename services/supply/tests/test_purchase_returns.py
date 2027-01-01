from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

from httpx import AsyncClient


async def _setup_po(
    client: AsyncClient, auth: dict[str, str], *, name_suffix: str = ""
) -> tuple[dict[str, Any], dict[str, Any], str, dict[str, Any]]:
    """创建租户内的供应商、仓库与单行草稿采购单。"""
    supplier_resp = await client.post(
        "/api/v1/suppliers",
        json={"name": f"退货供应商{name_suffix}"},
        headers=auth,
    )
    assert supplier_resp.status_code == 201, supplier_resp.text
    warehouse_resp = await client.post(
        "/api/v1/warehouses",
        json={"name": f"退货仓{name_suffix}", "type": "self"},
        headers=auth,
    )
    assert warehouse_resp.status_code == 201, warehouse_resp.text
    sku = str(uuid4())
    po_resp = await client.post(
        "/api/v1/purchase-orders",
        json={
            "code": f"PO-{uuid4().hex[:10]}",
            "supplier_id": supplier_resp.json()["id"],
            "currency": "CNY",
            "lines": [{"sku_id": sku, "qty": 100, "price": "3.00"}],
        },
        headers=auth,
    )
    assert po_resp.status_code == 201, po_resp.text
    return (
        dict(supplier_resp.json()),
        dict(warehouse_resp.json()),
        sku,
        dict(po_resp.json()),
    )


async def _stock_in(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, sku_id: str, qty: int
) -> None:
    resp = await client.post(
        "/api/v1/inventory-adjustments",
        json={
            "warehouse_id": warehouse_id,
            "sku_id": sku_id,
            "change_type": "inbound",
            "qty": qty,
        },
        headers=auth,
    )
    assert resp.status_code == 200, resp.text


async def _create_return(
    client: AsyncClient,
    auth: dict[str, str],
    po_id: str,
    warehouse_id: str,
    lines: list[dict[str, Any]],
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "code": f"PR-{uuid4().hex[:10]}",
        "po_id": po_id,
        "warehouse_id": warehouse_id,
        "lines": lines,
    }
    payload.update(overrides)
    resp = await client.post("/api/v1/purchase-returns", json=payload, headers=auth)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _return_transition(
    client: AsyncClient, auth: dict[str, str], return_id: str, action: str
) -> Any:
    return await client.post(
        f"/api/v1/purchase-returns/{return_id}/transitions",
        json={"action": action},
        headers=auth,
    )


async def _balance_on_hand(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, sku_id: str
) -> int:
    resp = await client.get(
        "/api/v1/inventory-balances",
        params={"warehouse_id": warehouse_id, "sku_id": sku_id},
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total"] == 1, data
    return int(data["items"][0]["on_hand"])


async def _ledgers(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, sku_id: str
) -> list[dict[str, Any]]:
    resp = await client.get(
        "/api/v1/inventory-ledger",
        params={"warehouse_id": warehouse_id, "sku_id": sku_id, "page_size": 200},
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    return [dict(item) for item in resp.json()["items"]]


async def test_purchase_return_confirm_deducts_stock_and_cancel(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    _, warehouse, sku, po = await _setup_po(client, auth)
    await _stock_in(client, auth, warehouse["id"], sku, 100)

    created_resp = await client.post(
        "/api/v1/purchase-returns",
        json={
            "code": "PR-001",
            "po_id": po["id"],
            "warehouse_id": warehouse["id"],
            "reason": "质量问题",
            "lines": [{"sku_id": sku, "qty": 30, "price": "3.00"}],
        },
        headers=auth,
    )
    assert created_resp.status_code == 201, created_resp.text
    created = created_resp.json()
    assert created["status"] == "draft"
    assert created["reason"] == "质量问题"
    ret_id = created["id"]

    detail = await client.get(f"/api/v1/purchase-returns/{ret_id}", headers=auth)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert len(detail_body["lines"]) == 1
    assert detail_body["lines"][0]["sku_id"] == sku
    assert detail_body["lines"][0]["qty"] == 30
    assert Decimal(detail_body["lines"][0]["price"]) == Decimal("3.00")

    # 重复编号 409
    dup_resp = await client.post(
        "/api/v1/purchase-returns",
        json={
            "code": "PR-001",
            "po_id": po["id"],
            "warehouse_id": warehouse["id"],
            "lines": [{"sku_id": sku, "qty": 1, "price": "3.00"}],
        },
        headers=auth,
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["code"] == "CONFLICT"

    # 采购单或仓库不存在 → 404
    for payload in (
        {
            "code": "PR-BAD-PO",
            "po_id": str(uuid4()),
            "warehouse_id": warehouse["id"],
            "lines": [{"sku_id": sku, "qty": 1, "price": "3.00"}],
        },
        {
            "code": "PR-BAD-WH",
            "po_id": po["id"],
            "warehouse_id": str(uuid4()),
            "lines": [{"sku_id": sku, "qty": 1, "price": "3.00"}],
        },
    ):
        bad = await client.post("/api/v1/purchase-returns", json=payload, headers=auth)
        assert bad.status_code == 404, payload

    confirmed = await _return_transition(client, auth, ret_id, "confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "completed"

    assert await _balance_on_hand(client, auth, warehouse["id"], sku) == 70
    items = await _ledgers(client, auth, warehouse["id"], sku)
    out_items = [item for item in items if item["change_type"] == "purchase_return_out"]
    assert len(out_items) == 1
    assert out_items[0]["qty_delta"] == -30
    assert out_items[0]["ref_type"] == "purchase_return"
    assert out_items[0]["ref_id"] == ret_id
    assert out_items[0]["before_qty"] == 100 and out_items[0]["after_qty"] == 70

    # 重复 confirm / completed 后 cancel 均 409
    assert (await _return_transition(client, auth, ret_id, "confirm")).status_code == 409
    assert (await _return_transition(client, auth, ret_id, "cancel")).status_code == 409

    # 库存不足：确认失败整体回滚，状态仍 draft 且库存不变
    too_much = await _create_return(
        client,
        auth,
        po["id"],
        warehouse["id"],
        [{"sku_id": sku, "qty": 999, "price": "3.00"}],
    )
    failed = await _return_transition(client, auth, too_much["id"], "confirm")
    assert failed.status_code == 409
    assert failed.json()["code"] == "CONFLICT"
    after_fail = await client.get(f"/api/v1/purchase-returns/{too_much['id']}", headers=auth)
    assert after_fail.json()["status"] == "draft"
    assert await _balance_on_hand(client, auth, warehouse["id"], sku) == 70
    items = await _ledgers(client, auth, warehouse["id"], sku)
    out_items = [item for item in items if item["change_type"] == "purchase_return_out"]
    assert len(out_items) == 1

    # 取消流程：draft → cancelled；取消后 confirm → 409
    to_cancel = await _create_return(
        client,
        auth,
        po["id"],
        warehouse["id"],
        [{"sku_id": sku, "qty": 5, "price": "3.00"}],
    )
    cancelled = await _return_transition(client, auth, to_cancel["id"], "cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    after_cancel = await _return_transition(client, auth, to_cancel["id"], "confirm")
    assert after_cancel.status_code == 409

    # 列表筛选 po_id 与分页
    listed = await client.get(
        "/api/v1/purchase-returns", params={"po_id": po["id"]}, headers=auth
    )
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 3
    assert len(data["items"]) == 3
    assert data["page"] == 1 and data["page_size"] == 20

    other_po = await client.get(
        "/api/v1/purchase-returns", params={"po_id": str(uuid4())}, headers=auth
    )
    assert other_po.json()["total"] == 0

    paginated = await client.get(
        "/api/v1/purchase-returns",
        params={"po_id": po["id"], "page": 2, "page_size": 2},
        headers=auth,
    )
    assert paginated.status_code == 200
    assert len(paginated.json()["items"]) == 1
    assert paginated.json()["page"] == 2 and paginated.json()["page_size"] == 2

    # 未知 action / 空明细 422
    bad_action = await client.post(
        f"/api/v1/purchase-returns/{ret_id}/transitions",
        json={"action": "approve"},
        headers=auth,
    )
    assert bad_action.status_code == 422
    empty_lines = await client.post(
        "/api/v1/purchase-returns",
        json={
            "code": "PR-EMPTY",
            "po_id": po["id"],
            "warehouse_id": warehouse["id"],
            "lines": [],
        },
        headers=auth,
    )
    assert empty_lines.status_code == 422


async def test_purchase_cross_tenant_404(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)

    supplier_a, warehouse_a, sku_a, po_a = await _setup_po(client, auth_a, name_suffix="-A")
    _, warehouse_b, sku_b, po_b = await _setup_po(client, auth_b, name_suffix="-B")

    ret_a = await _create_return(
        client,
        auth_a,
        po_a["id"],
        warehouse_a["id"],
        [{"sku_id": sku_a, "qty": 1, "price": "1.00"}],
    )
    ret_b = await _create_return(
        client,
        auth_b,
        po_b["id"],
        warehouse_b["id"],
        [{"sku_id": sku_b, "qty": 1, "price": "1.00"}],
    )

    # B 不能引用 A 的供应商建采购单
    cross_po = await client.post(
        "/api/v1/purchase-orders",
        json={
            "code": "PO-CROSS",
            "supplier_id": supplier_a["id"],
            "currency": "CNY",
            "lines": [{"sku_id": sku_b, "qty": 1, "price": "1.00"}],
        },
        headers=auth_b,
    )
    assert cross_po.status_code == 404

    # B 读不到/改不了 A 的采购单
    cross_get = await client.get(f"/api/v1/purchase-orders/{po_a['id']}", headers=auth_b)
    assert cross_get.status_code == 404
    cross_approvals = await client.get(
        f"/api/v1/purchase-orders/{po_a['id']}/approvals", headers=auth_b
    )
    assert cross_approvals.status_code == 404
    cross_transition = await client.post(
        f"/api/v1/purchase-orders/{po_a['id']}/transitions",
        json={"action": "submit"},
        headers=auth_b,
    )
    assert cross_transition.status_code == 404

    list_a = await client.get("/api/v1/purchase-orders", headers=auth_a)
    list_b = await client.get("/api/v1/purchase-orders", headers=auth_b)
    assert [item["id"] for item in list_a.json()["items"]] == [po_a["id"]]
    assert [item["id"] for item in list_b.json()["items"]] == [po_b["id"]]

    # B 不能用 A 的采购单或 A 的仓库建退货单
    cross_po_ref = await client.post(
        "/api/v1/purchase-returns",
        json={
            "code": "PR-CROSS-1",
            "po_id": po_a["id"],
            "warehouse_id": warehouse_b["id"],
            "lines": [{"sku_id": sku_b, "qty": 1, "price": "1.00"}],
        },
        headers=auth_b,
    )
    assert cross_po_ref.status_code == 404

    cross_wh_ref = await client.post(
        "/api/v1/purchase-returns",
        json={
            "code": "PR-CROSS-2",
            "po_id": po_b["id"],
            "warehouse_id": warehouse_a["id"],
            "lines": [{"sku_id": sku_b, "qty": 1, "price": "1.00"}],
        },
        headers=auth_b,
    )
    assert cross_wh_ref.status_code == 404

    # B 读不到/确认不了 A 的退货单
    cross_ret_get = await client.get(f"/api/v1/purchase-returns/{ret_a['id']}", headers=auth_b)
    assert cross_ret_get.status_code == 404
    cross_ret_transition = await _return_transition(client, auth_b, ret_a["id"], "confirm")
    assert cross_ret_transition.status_code == 404

    returns_a = await client.get("/api/v1/purchase-returns", headers=auth_a)
    returns_b = await client.get("/api/v1/purchase-returns", headers=auth_b)
    assert [item["id"] for item in returns_a.json()["items"]] == [ret_a["id"]]
    assert [item["id"] for item in returns_b.json()["items"]] == [ret_b["id"]]
