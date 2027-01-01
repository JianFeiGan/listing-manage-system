from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

import jwt
from httpx import AsyncClient


async def _make_supplier(
    client: AsyncClient, auth: dict[str, str], name: str = "采购供应商"
) -> dict[str, Any]:
    resp = await client.post("/api/v1/suppliers", json={"name": name}, headers=auth)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _make_warehouse(
    client: AsyncClient, auth: dict[str, str], name: str = "主仓"
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/warehouses", json={"name": name, "type": "self"}, headers=auth
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


def _po_payload(
    supplier_id: str,
    lines: list[dict[str, Any]],
    *,
    code: str | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "code": code or f"PO-{uuid4().hex[:10]}",
        "supplier_id": supplier_id,
        "currency": "CNY",
        "lines": lines,
    }
    payload.update(overrides)
    return payload


async def _create_po(
    client: AsyncClient,
    auth: dict[str, str],
    supplier_id: str,
    lines: list[dict[str, Any]],
    **overrides: Any,
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(supplier_id, lines, **overrides),
        headers=auth,
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _transition(
    client: AsyncClient, auth: dict[str, str], po_id: str, action: str, **extra: Any
) -> Any:
    return await client.post(
        f"/api/v1/purchase-orders/{po_id}/transitions",
        json={"action": action, **extra},
        headers=auth,
    )


async def _balances(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, sku_id: str
) -> dict[str, Any]:
    resp = await client.get(
        "/api/v1/inventory-balances",
        params={"warehouse_id": warehouse_id, "sku_id": sku_id},
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total"] == 1, data
    return dict(data["items"][0])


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


async def test_purchase_order_full_lifecycle_to_inbound(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    warehouse = await _make_warehouse(client, auth)
    sku_a, sku_b = str(uuid4()), str(uuid4())

    created = await _create_po(
        client,
        auth,
        supplier["id"],
        [
            {"sku_id": sku_a, "qty": 10, "price": "5.50"},
            {"sku_id": sku_b, "qty": 4, "price": "2.00"},
        ],
    )
    po_id = created["id"]
    assert created["status"] == "draft"
    assert Decimal(created["total_amount"]) == Decimal("63.00")
    assert created["currency"] == "CNY"
    assert len(created["lines"]) == 2
    assert all(line["received_qty"] == 0 for line in created["lines"])
    line_a = next(line for line in created["lines"] if line["sku_id"] == sku_a)
    line_b = next(line for line in created["lines"] if line["sku_id"] == sku_b)

    submitted = await _transition(client, auth, po_id, "submit")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "pending_approval"

    approved = await _transition(client, auth, po_id, "approve", comment="同意采购")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    approvals = await client.get(f"/api/v1/purchase-orders/{po_id}/approvals", headers=auth)
    assert approvals.status_code == 200
    records = approvals.json()
    assert len(records) == 1
    record = records[0]
    token = auth["Authorization"].split(" ", 1)[1]
    expected_user = jwt.decode(token, options={"verify_signature": False})["sub"]
    assert record["biz_type"] == "purchase_order"
    assert record["biz_id"] == po_id
    assert record["node"] == "pending_approval"
    assert record["decision"] == "approved"
    assert record["approver_id"] == expected_user
    assert record["comment"] == "同意采购"

    ordered = await _transition(client, auth, po_id, "order")
    assert ordered.status_code == 200
    assert ordered.json()["status"] == "ordered"

    # 部分收货：仅收 line_a 4 件
    partial = await _transition(
        client,
        auth,
        po_id,
        "receive",
        warehouse_id=warehouse["id"],
        lines=[{"line_id": line_a["id"], "qty": 4}],
    )
    assert partial.status_code == 200, partial.text
    partial_body = partial.json()
    assert partial_body["status"] == "partially_received"
    partial_lines = {line["id"]: line for line in partial_body["lines"]}
    assert partial_lines[line_a["id"]]["received_qty"] == 4
    assert partial_lines[line_b["id"]]["received_qty"] == 0
    assert Decimal(partial_lines[line_a["id"]]["price"]) == Decimal("5.50")

    bal_a = await _balances(client, auth, warehouse["id"], sku_a)
    assert bal_a["on_hand"] == 4
    assert bal_a["available"] == 4
    ledgers_a = await _ledgers(client, auth, warehouse["id"], sku_a)
    assert len(ledgers_a) == 1
    assert ledgers_a[0]["change_type"] == "inbound"
    assert ledgers_a[0]["qty_delta"] == 4
    assert ledgers_a[0]["ref_type"] == "purchase_order"
    assert ledgers_a[0]["ref_id"] == po_id
    assert ledgers_a[0]["before_qty"] == 0 and ledgers_a[0]["after_qty"] == 4

    # 省略 lines：对所有未收齐行按剩余数量全额收货
    rest = await _transition(client, auth, po_id, "receive", warehouse_id=warehouse["id"])
    assert rest.status_code == 200, rest.text
    rest_body = rest.json()
    assert rest_body["status"] == "received"
    rest_lines = {line["id"]: line for line in rest_body["lines"]}
    assert rest_lines[line_a["id"]]["received_qty"] == 10
    assert rest_lines[line_b["id"]]["received_qty"] == 4

    bal_a = await _balances(client, auth, warehouse["id"], sku_a)
    assert bal_a["on_hand"] == 10
    assert bal_a["available"] == 10
    ledgers_a = await _ledgers(client, auth, warehouse["id"], sku_a)
    assert len(ledgers_a) == 2
    assert sum(item["qty_delta"] for item in ledgers_a) == bal_a["on_hand"] == 10
    assert all(item["change_type"] == "inbound" for item in ledgers_a)

    bal_b = await _balances(client, auth, warehouse["id"], sku_b)
    assert bal_b["on_hand"] == 4
    ledgers_b = await _ledgers(client, auth, warehouse["id"], sku_b)
    assert len(ledgers_b) == 1
    assert ledgers_b[0]["qty_delta"] == 4
    assert sum(item["qty_delta"] for item in ledgers_b) == bal_b["on_hand"]

    closed = await _transition(client, auth, po_id, "close")
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    detail = await client.get(f"/api/v1/purchase-orders/{po_id}", headers=auth)
    assert detail.status_code == 200
    assert detail.json()["status"] == "closed"
    assert len(detail.json()["lines"]) == 2

    listed = await client.get(
        "/api/v1/purchase-orders", params={"status": "closed"}, headers=auth
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == po_id


async def test_purchase_order_invalid_transitions_409(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    warehouse = await _make_warehouse(client, auth)
    sku = str(uuid4())
    po = await _create_po(
        client, auth, supplier["id"], [{"sku_id": sku, "qty": 5, "price": "1.00"}]
    )
    po_id = po["id"]

    # draft 不能直接 approve/order/receive/close
    for action, extra in (
        ("approve", {}),
        ("order", {}),
        ("receive", {"warehouse_id": warehouse["id"]}),
        ("close", {}),
    ):
        resp = await _transition(client, auth, po_id, action, **extra)
        assert resp.status_code == 409, (action, resp.text)
        assert resp.json()["code"] == "CONFLICT"

    approvals = await client.get(f"/api/v1/purchase-orders/{po_id}/approvals", headers=auth)
    assert approvals.json() == []

    assert (await _transition(client, auth, po_id, "submit")).status_code == 200

    # pending_approval 不能直接 order
    assert (await _transition(client, auth, po_id, "order")).status_code == 409

    assert (await _transition(client, auth, po_id, "approve")).status_code == 200

    # approved 未 order 不能直接 receive
    too_early = await _transition(
        client, auth, po_id, "receive", warehouse_id=warehouse["id"]
    )
    assert too_early.status_code == 409

    assert (await _transition(client, auth, po_id, "order")).status_code == 200

    # ordered 之后不能 cancel
    assert (await _transition(client, auth, po_id, "cancel")).status_code == 409

    received = await _transition(
        client, auth, po_id, "receive", warehouse_id=warehouse["id"]
    )
    assert received.status_code == 200
    assert received.json()["status"] == "received"

    # received 后再 receive / cancel 均 409
    again = await _transition(client, auth, po_id, "receive", warehouse_id=warehouse["id"])
    assert again.status_code == 409
    assert (await _transition(client, auth, po_id, "cancel")).status_code == 409

    assert (await _transition(client, auth, po_id, "close")).status_code == 200

    # closed 后任意操作均 409
    for action, extra in (
        ("submit", {}),
        ("approve", {}),
        ("order", {}),
        ("receive", {"warehouse_id": warehouse["id"]}),
        ("close", {}),
        ("cancel", {}),
    ):
        resp = await _transition(client, auth, po_id, action, **extra)
        assert resp.status_code == 409, (action, resp.text)

    # draft 可直接取消，取消后不可再流转
    po2 = await _create_po(
        client, auth, supplier["id"], [{"sku_id": sku, "qty": 1, "price": "1.00"}]
    )
    cancelled = await _transition(client, auth, po2["id"], "cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (await _transition(client, auth, po2["id"], "submit")).status_code == 409


async def test_purchase_order_approve_requires_approve_permission_403(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    full_auth = make_auth(tenant_id)
    writer = make_auth(tenant_id, ("supply:read", "supply:write"))
    approver = make_auth(tenant_id, ("supply:approve",))
    reader = make_auth(tenant_id, ("supply:read",))

    supplier = await _make_supplier(client, full_auth)
    sku = str(uuid4())
    po = await _create_po(
        client, full_auth, supplier["id"], [{"sku_id": sku, "qty": 3, "price": "2.00"}]
    )
    po_id = po["id"]

    # 只有 read+write 的用户可以 submit，但不能 approve/reject
    assert (await _transition(client, writer, po_id, "submit")).status_code == 200
    for action in ("approve", "reject"):
        resp = await _transition(client, writer, po_id, action)
        assert resp.status_code == 403, (action, resp.text)
        assert resp.json()["code"] == "PERMISSION_DENIED"

    detail = await client.get(f"/api/v1/purchase-orders/{po_id}", headers=full_auth)
    assert detail.json()["status"] == "pending_approval"
    approvals = await client.get(f"/api/v1/purchase-orders/{po_id}/approvals", headers=full_auth)
    assert approvals.json() == []

    # 没有任何写/审批权限：transition 一律 403
    assert (await _transition(client, reader, po_id, "submit")).status_code == 403

    # 只有 supply:approve 的用户可以 approve，随后 writer 可 order
    approved = await _transition(client, approver, po_id, "approve", comment="审批通过")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    ordered = await _transition(client, writer, po_id, "order")
    assert ordered.status_code == 200
    assert ordered.json()["status"] == "ordered"

    # reject 流程：pending_approval → draft 并写 rejected 记录
    po2 = await _create_po(
        client, writer, supplier["id"], [{"sku_id": sku, "qty": 1, "price": "1.00"}]
    )
    assert (await _transition(client, writer, po2["id"], "submit")).status_code == 200
    rejected = await _transition(client, approver, po2["id"], "reject", comment="价格偏高")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "draft"
    records = (
        await client.get(f"/api/v1/purchase-orders/{po2['id']}/approvals", headers=full_auth)
    ).json()
    assert len(records) == 1
    assert records[0]["decision"] == "rejected"
    assert records[0]["comment"] == "价格偏高"


async def test_purchase_order_receive_over_qty_409_rollback(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    warehouse = await _make_warehouse(client, auth)
    sku_a, sku_b = str(uuid4()), str(uuid4())
    po = await _create_po(
        client,
        auth,
        supplier["id"],
        [
            {"sku_id": sku_a, "qty": 5, "price": "1.00"},
            {"sku_id": sku_b, "qty": 5, "price": "1.00"},
        ],
    )
    po_id = po["id"]
    line_a = next(line for line in po["lines"] if line["sku_id"] == sku_a)
    line_b = next(line for line in po["lines"] if line["sku_id"] == sku_b)
    assert (await _transition(client, auth, po_id, "submit")).status_code == 200
    assert (await _transition(client, auth, po_id, "approve")).status_code == 200
    assert (await _transition(client, auth, po_id, "order")).status_code == 200

    first = await _transition(
        client,
        auth,
        po_id,
        "receive",
        warehouse_id=warehouse["id"],
        lines=[{"line_id": line_a["id"], "qty": 2}],
    )
    assert first.status_code == 200
    assert first.json()["status"] == "partially_received"

    # 第二条超收：整单冲突，第一条也不能生效
    over = await _transition(
        client,
        auth,
        po_id,
        "receive",
        warehouse_id=warehouse["id"],
        lines=[
            {"line_id": line_a["id"], "qty": 1},
            {"line_id": line_b["id"], "qty": 6},
        ],
    )
    assert over.status_code == 409
    assert over.json()["code"] == "CONFLICT"

    detail = (await client.get(f"/api/v1/purchase-orders/{po_id}", headers=auth)).json()
    assert detail["status"] == "partially_received"
    lines_by_id = {line["id"]: line for line in detail["lines"]}
    assert lines_by_id[line_a["id"]]["received_qty"] == 2
    assert lines_by_id[line_b["id"]]["received_qty"] == 0

    bal_a = await _balances(client, auth, warehouse["id"], sku_a)
    assert bal_a["on_hand"] == 2
    ledgers_a = await _ledgers(client, auth, warehouse["id"], sku_a)
    assert len(ledgers_a) == 1
    assert ledgers_a[0]["qty_delta"] == 2

    # 未收货的 sku 不产生余额
    missing = await client.get(
        "/api/v1/inventory-balances",
        params={"warehouse_id": warehouse["id"], "sku_id": sku_b},
        headers=auth,
    )
    assert missing.json()["total"] == 0

    # line_id 不属于本单 → 404
    foreign_line = await _transition(
        client,
        auth,
        po_id,
        "receive",
        warehouse_id=warehouse["id"],
        lines=[{"line_id": str(uuid4()), "qty": 1}],
    )
    assert foreign_line.status_code == 404

    # 单条超收（received 2 + 4 > 5）→ 409
    single_over = await _transition(
        client,
        auth,
        po_id,
        "receive",
        warehouse_id=warehouse["id"],
        lines=[{"line_id": line_a["id"], "qty": 4}],
    )
    assert single_over.status_code == 409

    # qty <= 0 → 422
    zero_qty = await _transition(
        client,
        auth,
        po_id,
        "receive",
        warehouse_id=warehouse["id"],
        lines=[{"line_id": line_a["id"], "qty": 0}],
    )
    assert zero_qty.status_code == 422

    # receive 缺 warehouse_id → 422；不存在的仓库 → 404
    no_wh = await _transition(client, auth, po_id, "receive")
    assert no_wh.status_code == 422
    assert no_wh.json()["code"] == "VALIDATION_ERROR"
    wrong_wh = await _transition(client, auth, po_id, "receive", warehouse_id=str(uuid4()))
    assert wrong_wh.status_code == 404


async def test_purchase_order_idempotency_key_and_duplicate_code(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    sku = str(uuid4())
    lines = [{"sku_id": sku, "qty": 2, "price": "3.00"}]

    payload = _po_payload(supplier["id"], lines, code="PO-IDEM-1", idempotency_key="idem-1")
    first = await client.post("/api/v1/purchase-orders", json=payload, headers=auth)
    assert first.status_code == 201, first.text
    po_id = first.json()["id"]

    # 同 key 重放：返回同一 id，且不再调用 product 内部接口
    same = await client.post("/api/v1/purchase-orders", json=payload, headers=auth)
    assert same.status_code in (200, 201), same.text
    assert same.json()["id"] == po_id
    assert mock_sku_resolve.calls == 1

    # 同 key 不同 code 仍返回原单
    other_code = _po_payload(
        supplier["id"], lines, code="PO-IDEM-2", idempotency_key="idem-1"
    )
    replay = await client.post("/api/v1/purchase-orders", json=other_code, headers=auth)
    assert replay.status_code in (200, 201)
    assert replay.json()["id"] == po_id

    # 不同 key 同 code → 409
    dup_code = _po_payload(
        supplier["id"], lines, code="PO-IDEM-1", idempotency_key="idem-2"
    )
    conflict = await client.post("/api/v1/purchase-orders", json=dup_code, headers=auth)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "CONFLICT"

    listed = await client.get("/api/v1/purchase-orders", headers=auth)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    # 不同 key 不同 code 正常新建
    fresh = _po_payload(supplier["id"], lines, code="PO-IDEM-3", idempotency_key="idem-3")
    created = await client.post("/api/v1/purchase-orders", json=fresh, headers=auth)
    assert created.status_code == 201
    assert created.json()["id"] != po_id

    # 不带幂等键时重复 code 同样 409
    no_key = _po_payload(supplier["id"], lines, code="PO-CODE-X")
    assert (
        await client.post("/api/v1/purchase-orders", json=no_key, headers=auth)
    ).status_code == 201
    no_key_dup = await client.post("/api/v1/purchase-orders", json=no_key, headers=auth)
    assert no_key_dup.status_code == 409

    filtered = await client.get(
        "/api/v1/purchase-orders",
        params={"supplier_id": supplier["id"], "page": 1, "page_size": 2},
        headers=auth,
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 3
    assert len(filtered.json()["items"]) == 2


async def test_purchase_order_sku_not_found_404(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    missing_sku = uuid4()
    mock_sku_resolve.missing_ids.add(str(missing_sku))

    resp = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(
            supplier["id"], [{"sku_id": str(missing_sku), "qty": 1, "price": "1.00"}]
        ),
        headers=auth,
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"

    listed = await client.get("/api/v1/purchase-orders", headers=auth)
    assert listed.json()["total"] == 0

    # 供应商不存在同样 404
    gone_supplier = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(
            str(uuid4()), [{"sku_id": str(uuid4()), "qty": 1, "price": "1.00"}]
        ),
        headers=auth,
    )
    assert gone_supplier.status_code == 404

    # 空明细行 422
    empty_lines = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(supplier["id"], []),
        headers=auth,
    )
    assert empty_lines.status_code == 422
    assert mock_sku_resolve.calls >= 1


async def test_purchase_order_lines_exceed_500_limit_422(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    sku = str(uuid4())
    too_many = [{"sku_id": sku, "qty": 1, "price": "1.00"} for _ in range(501)]

    resp = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(supplier["id"], too_many),
        headers=auth,
    )
    assert resp.status_code == 422

    listed = await client.get("/api/v1/purchase-orders", headers=auth)
    assert listed.json()["total"] == 0
    assert mock_sku_resolve.calls == 0


async def test_purchase_order_currency_must_be_three_chars_422(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    lines = [{"sku_id": str(uuid4()), "qty": 1, "price": "1.00"}]

    too_short = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(supplier["id"], lines, currency="CN"),
        headers=auth,
    )
    assert too_short.status_code == 422

    too_long = await client.post(
        "/api/v1/purchase-orders",
        json=_po_payload(supplier["id"], lines, currency="CNYY"),
        headers=auth,
    )
    assert too_long.status_code == 422

    listed = await client.get("/api/v1/purchase-orders", headers=auth)
    assert listed.json()["total"] == 0


async def test_purchase_order_transition_comment_exceeds_500_422(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    """审批意见超过 varchar(500)：approve 与 reject 均 422，且不落库状态或审批记录。"""
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    supplier = await _make_supplier(client, auth)
    sku = str(uuid4())
    po = await _create_po(
        client, auth, supplier["id"], [{"sku_id": sku, "qty": 1, "price": "1.00"}]
    )
    po_id = po["id"]
    assert (await _transition(client, auth, po_id, "submit")).status_code == 200

    too_long = "意" * 501
    for action in ("approve", "reject"):
        resp = await _transition(client, auth, po_id, action, comment=too_long)
        assert resp.status_code == 422, (action, resp.text)

    detail = await client.get(f"/api/v1/purchase-orders/{po_id}", headers=auth)
    assert detail.json()["status"] == "pending_approval"
    approvals = await client.get(f"/api/v1/purchase-orders/{po_id}/approvals", headers=auth)
    assert approvals.json() == []
