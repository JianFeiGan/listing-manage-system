from __future__ import annotations

from typing import Any
from uuid import uuid4

from httpx import AsyncClient
from lms_shared.db import set_tenant
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def _make_warehouse(
    client: AsyncClient, auth: dict[str, str], name: str
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/warehouses", json={"name": name, "type": "self"}, headers=auth
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _inbound(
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


async def _balance(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, sku_id: str
) -> dict[str, Any] | None:
    resp = await client.get(
        "/api/v1/inventory-balances",
        params={"warehouse_id": warehouse_id, "sku_id": sku_id},
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    if data["total"] == 0:
        return None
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


async def _create_transfer(
    client: AsyncClient,
    auth: dict[str, str],
    from_warehouse_id: str,
    to_warehouse_id: str,
    lines: list[dict[str, Any]],
    *,
    code: str | None = None,
) -> Any:
    return await client.post(
        "/api/v1/stock-transfers",
        json={
            "code": code or f"ST-{uuid4().hex[:10]}",
            "from_warehouse_id": from_warehouse_id,
            "to_warehouse_id": to_warehouse_id,
            "lines": lines,
        },
        headers=auth,
    )


async def _transfer_transition(
    client: AsyncClient, auth: dict[str, str], transfer_id: str, action: str
) -> Any:
    return await client.post(
        f"/api/v1/stock-transfers/{transfer_id}/transitions",
        json={"action": action},
        headers=auth,
    )


async def _create_count(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, *, code: str | None = None
) -> Any:
    return await client.post(
        "/api/v1/stock-counts",
        json={"code": code or f"SC-{uuid4().hex[:10]}", "warehouse_id": warehouse_id},
        headers=auth,
    )


async def _count_transition(
    client: AsyncClient, auth: dict[str, str], count_id: str, action: str
) -> Any:
    return await client.post(
        f"/api/v1/stock-counts/{count_id}/transitions",
        json={"action": action},
        headers=auth,
    )


async def _put_count_lines(
    client: AsyncClient, auth: dict[str, str], count_id: str, lines: list[dict[str, Any]]
) -> Any:
    return await client.put(
        f"/api/v1/stock-counts/{count_id}/lines",
        json={"lines": lines},
        headers=auth,
    )


async def test_stock_transfer_ship_receive_conserves_stock_and_ledger(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    wh_a = await _make_warehouse(client, auth, "调出仓")
    wh_b = await _make_warehouse(client, auth, "调入仓")
    sku = str(uuid4())
    await _inbound(client, auth, wh_a["id"], sku, 100)

    created = await _create_transfer(
        client,
        auth,
        wh_a["id"],
        wh_b["id"],
        [{"sku_id": sku, "qty": 30}],
        code="ST-001",
    )
    assert created.status_code == 201, created.text
    transfer = created.json()
    transfer_id = transfer["id"]
    assert transfer["status"] == "draft"
    assert transfer["from_warehouse_id"] == wh_a["id"]
    assert transfer["to_warehouse_id"] == wh_b["id"]
    assert len(transfer["lines"]) == 1
    assert transfer["lines"][0]["sku_id"] == sku
    assert transfer["lines"][0]["qty"] == 30

    shipped = await _transfer_transition(client, auth, transfer_id, "ship")
    assert shipped.status_code == 200, shipped.text
    assert shipped.json()["status"] == "in_transit"

    bal_a = await _balance(client, auth, wh_a["id"], sku)
    assert bal_a is not None
    assert bal_a["on_hand"] == 70 and bal_a["available"] == 70
    bal_b = await _balance(client, auth, wh_b["id"], sku)
    assert bal_b is not None
    assert bal_b["in_transit"] == 30
    assert bal_b["on_hand"] == 0 and bal_b["available"] == 0

    ledgers_a = await _ledgers(client, auth, wh_a["id"], sku)
    out_items = [item for item in ledgers_a if item["change_type"] == "transfer_out"]
    assert len(out_items) == 1
    assert out_items[0]["qty_delta"] == -30
    assert out_items[0]["ref_type"] == "stock_transfer"
    assert out_items[0]["ref_id"] == transfer_id
    assert await _ledgers(client, auth, wh_b["id"], sku) == []

    received = await _transfer_transition(client, auth, transfer_id, "receive")
    assert received.status_code == 200, received.text
    assert received.json()["status"] == "received"

    bal_b = await _balance(client, auth, wh_b["id"], sku)
    assert bal_b is not None
    assert bal_b["in_transit"] == 0
    assert bal_b["on_hand"] == 30 and bal_b["available"] == 30

    ledgers_b = await _ledgers(client, auth, wh_b["id"], sku)
    assert len(ledgers_b) == 1
    assert ledgers_b[0]["change_type"] == "transfer_in"
    assert ledgers_b[0]["qty_delta"] == 30
    assert ledgers_b[0]["ref_type"] == "stock_transfer"
    assert ledgers_b[0]["ref_id"] == transfer_id

    # 两仓 on_hand 守恒，且每仓 on_hand == 流水 qty_delta 之和
    bal_a = await _balance(client, auth, wh_a["id"], sku)
    bal_b = await _balance(client, auth, wh_b["id"], sku)
    assert bal_a is not None and bal_b is not None
    assert bal_a["on_hand"] + bal_b["on_hand"] == 100
    ledgers_a = await _ledgers(client, auth, wh_a["id"], sku)
    ledgers_b = await _ledgers(client, auth, wh_b["id"], sku)
    assert sum(item["qty_delta"] for item in ledgers_a) == bal_a["on_hand"]
    assert sum(item["qty_delta"] for item in ledgers_b) == bal_b["on_hand"]

    detail = await client.get(f"/api/v1/stock-transfers/{transfer_id}", headers=auth)
    assert detail.status_code == 200
    assert detail.json()["status"] == "received"
    assert len(detail.json()["lines"]) == 1

    listed = await client.get(
        "/api/v1/stock-transfers", params={"status": "received"}, headers=auth
    )
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == transfer_id
    assert data["page"] == 1 and data["page_size"] == 20


async def test_stock_transfer_ship_insufficient_stock_409_rollback(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    wh_a = await _make_warehouse(client, auth, "调出仓")
    wh_b = await _make_warehouse(client, auth, "调入仓")
    sku = str(uuid4())
    await _inbound(client, auth, wh_a["id"], sku, 10)

    created = await _create_transfer(
        client, auth, wh_a["id"], wh_b["id"], [{"sku_id": sku, "qty": 20}]
    )
    assert created.status_code == 201, created.text
    transfer_id = created.json()["id"]

    failed = await _transfer_transition(client, auth, transfer_id, "ship")
    assert failed.status_code == 409
    assert failed.json()["code"] == "CONFLICT"

    detail = await client.get(f"/api/v1/stock-transfers/{transfer_id}", headers=auth)
    assert detail.json()["status"] == "draft"

    bal_a = await _balance(client, auth, wh_a["id"], sku)
    assert bal_a is not None
    assert bal_a["on_hand"] == 10
    assert bal_a["available"] == 10
    ledgers_a = await _ledgers(client, auth, wh_a["id"], sku)
    assert len(ledgers_a) == 1
    assert await _balance(client, auth, wh_b["id"], sku) is None
    assert await _ledgers(client, auth, wh_b["id"], sku) == []

    # 多行调拨：后续行库存不足时，前序行的扣减与在途也整体回滚
    sku_ok = str(uuid4())
    sku_short = str(uuid4())
    await _inbound(client, auth, wh_a["id"], sku_ok, 10)
    await _inbound(client, auth, wh_a["id"], sku_short, 5)
    multi = await _create_transfer(
        client,
        auth,
        wh_a["id"],
        wh_b["id"],
        [{"sku_id": sku_ok, "qty": 5}, {"sku_id": sku_short, "qty": 20}],
    )
    assert multi.status_code == 201, multi.text
    multi_failed = await _transfer_transition(client, auth, multi.json()["id"], "ship")
    assert multi_failed.status_code == 409
    multi_detail = await client.get(
        f"/api/v1/stock-transfers/{multi.json()['id']}", headers=auth
    )
    assert multi_detail.json()["status"] == "draft"
    bal_ok = await _balance(client, auth, wh_a["id"], sku_ok)
    assert bal_ok is not None
    assert bal_ok["on_hand"] == 10
    ledgers_ok = await _ledgers(client, auth, wh_a["id"], sku_ok)
    assert len(ledgers_ok) == 1
    assert await _balance(client, auth, wh_b["id"], sku_ok) is None


async def test_stock_transfer_invalid_transitions_and_same_warehouse_422(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)
    wh_1 = await _make_warehouse(client, auth_a, "一号仓")
    wh_2 = await _make_warehouse(client, auth_a, "二号仓")
    wh_b = await _make_warehouse(client, auth_b, "B 租户仓")
    sku = str(uuid4())

    same = await _create_transfer(
        client, auth_a, wh_1["id"], wh_1["id"], [{"sku_id": sku, "qty": 1}]
    )
    assert same.status_code == 422
    assert same.json()["code"] == "VALIDATION_ERROR"
    assert same.json()["message"] == "调出仓与调入仓不能相同"

    # 仓库不存在或跨租户 → 404
    missing_from = await _create_transfer(
        client, auth_a, str(uuid4()), wh_2["id"], [{"sku_id": sku, "qty": 1}]
    )
    assert missing_from.status_code == 404
    missing_to = await _create_transfer(
        client, auth_a, wh_1["id"], str(uuid4()), [{"sku_id": sku, "qty": 1}]
    )
    assert missing_to.status_code == 404
    cross_wh = await _create_transfer(
        client, auth_a, wh_1["id"], wh_b["id"], [{"sku_id": sku, "qty": 1}]
    )
    assert cross_wh.status_code == 404

    # 空明细 422
    empty = await _create_transfer(client, auth_a, wh_1["id"], wh_2["id"], [])
    assert empty.status_code == 422

    created = await _create_transfer(
        client, auth_a, wh_1["id"], wh_2["id"], [{"sku_id": sku, "qty": 5}], code="ST-DUP"
    )
    assert created.status_code == 201, created.text
    transfer_id = created.json()["id"]
    dup = await _create_transfer(
        client, auth_a, wh_1["id"], wh_2["id"], [{"sku_id": sku, "qty": 5}], code="ST-DUP"
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "CONFLICT"

    # draft 不能直接 receive
    too_early = await _transfer_transition(client, auth_a, transfer_id, "receive")
    assert too_early.status_code == 409

    # draft 可直接取消，取消后不可 ship/receive/cancel
    cancelled = await _transfer_transition(client, auth_a, transfer_id, "cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    for action in ("ship", "receive", "cancel"):
        resp = await _transfer_transition(client, auth_a, transfer_id, action)
        assert resp.status_code == 409, (action, resp.text)

    await _inbound(client, auth_a, wh_1["id"], sku, 10)
    second = await _create_transfer(
        client, auth_a, wh_1["id"], wh_2["id"], [{"sku_id": sku, "qty": 3}]
    )
    assert second.status_code == 201
    second_id = second.json()["id"]
    assert (await _transfer_transition(client, auth_a, second_id, "ship")).status_code == 200
    # in_transit 状态不可 cancel
    in_transit_cancel = await _transfer_transition(client, auth_a, second_id, "cancel")
    assert in_transit_cancel.status_code == 409
    assert (await _transfer_transition(client, auth_a, second_id, "receive")).status_code == 200
    # 重复 receive → 409
    again = await _transfer_transition(client, auth_a, second_id, "receive")
    assert again.status_code == 409

    # 跨租户 GET / transitions → 404
    cross_get = await client.get(f"/api/v1/stock-transfers/{second_id}", headers=auth_b)
    assert cross_get.status_code == 404
    cross_transition = await _transfer_transition(client, auth_b, second_id, "cancel")
    assert cross_transition.status_code == 404
    list_b = await client.get("/api/v1/stock-transfers", headers=auth_b)
    assert list_b.json()["total"] == 0


async def test_stock_count_snapshot_count_adjust_and_complete(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    wh = await _make_warehouse(client, auth, "盘点仓")
    sku_1, sku_2 = str(uuid4()), str(uuid4())
    await _inbound(client, auth, wh["id"], sku_1, 100)
    await _inbound(client, auth, wh["id"], sku_2, 50)

    created = await _create_count(client, auth, wh["id"], code="SC-001")
    assert created.status_code == 201, created.text
    count = created.json()
    count_id = count["id"]
    assert count["status"] == "draft"
    assert count["warehouse_id"] == wh["id"]
    assert count["lines"] == []

    # 重复编号 409
    dup = await _create_count(client, auth, wh["id"], code="SC-001")
    assert dup.status_code == 409
    assert dup.json()["code"] == "CONFLICT"

    started = await _count_transition(client, auth, count_id, "start")
    assert started.status_code == 200, started.text
    started_body = started.json()
    assert started_body["status"] == "counting"
    assert len(started_body["lines"]) == 2
    snapshot = {line["sku_id"]: line for line in started_body["lines"]}
    assert snapshot[sku_1]["book_qty"] == 100
    assert snapshot[sku_1]["counted_qty"] is None
    assert snapshot[sku_2]["book_qty"] == 50
    assert snapshot[sku_2]["counted_qty"] is None

    put = await _put_count_lines(
        client,
        auth,
        count_id,
        [
            {"sku_id": sku_1, "counted_qty": 90},
            {"sku_id": sku_2, "counted_qty": 50},
        ],
    )
    assert put.status_code == 200, put.text
    updated = {line["sku_id"]: line for line in put.json()["lines"]}
    assert updated[sku_1]["book_qty"] == 100
    assert updated[sku_1]["counted_qty"] == 90
    assert updated[sku_2]["book_qty"] == 50
    assert updated[sku_2]["counted_qty"] == 50

    completed = await _count_transition(client, auth, count_id, "complete")
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"

    bal_1 = await _balance(client, auth, wh["id"], sku_1)
    bal_2 = await _balance(client, auth, wh["id"], sku_2)
    assert bal_1 is not None and bal_2 is not None
    assert bal_1["on_hand"] == 90
    assert bal_2["on_hand"] == 50

    ledgers_1 = await _ledgers(client, auth, wh["id"], sku_1)
    adjust_1 = [item for item in ledgers_1 if item["change_type"] == "count_adjust"]
    assert len(adjust_1) == 1
    assert adjust_1[0]["qty_delta"] == -10
    assert adjust_1[0]["ref_type"] == "stock_count"
    assert adjust_1[0]["ref_id"] == count_id
    assert adjust_1[0]["before_qty"] == 100 and adjust_1[0]["after_qty"] == 90
    assert sum(item["qty_delta"] for item in ledgers_1) == bal_1["on_hand"]

    ledgers_2 = await _ledgers(client, auth, wh["id"], sku_2)
    assert [item for item in ledgers_2 if item["change_type"] == "count_adjust"] == []
    assert sum(item["qty_delta"] for item in ledgers_2) == bal_2["on_hand"]

    detail = await client.get(f"/api/v1/stock-counts/{count_id}", headers=auth)
    assert detail.status_code == 200
    assert detail.json()["status"] == "completed"
    assert len(detail.json()["lines"]) == 2

    listed = await client.get("/api/v1/stock-counts", params={"status": "completed"}, headers=auth)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == count_id
    assert listed.json()["page"] == 1 and listed.json()["page_size"] == 20


async def test_stock_count_manual_line_and_guards(
    client: AsyncClient,
    make_auth: Any,
    mock_sku_resolve: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    wh = await _make_warehouse(client, auth, "盘点仓")
    sku_seeded, sku_new = str(uuid4()), str(uuid4())
    await _inbound(client, auth, wh["id"], sku_seeded, 40)

    created = await _create_count(client, auth, wh["id"])
    assert created.status_code == 201
    count_id = created.json()["id"]

    # start 前 PUT lines → 409
    before_start = await _put_count_lines(
        client, auth, count_id, [{"sku_id": sku_seeded, "counted_qty": 1}]
    )
    assert before_start.status_code == 409

    started = await _count_transition(client, auth, count_id, "start")
    assert started.status_code == 200
    assert len(started.json()["lines"]) == 1

    # 快照之后才入库的新 SKU：PUT 时新增明细，book_qty 取当前账面
    await _inbound(client, auth, wh["id"], sku_new, 25)
    added = await _put_count_lines(
        client, auth, count_id, [{"sku_id": sku_new, "counted_qty": 24}]
    )
    assert added.status_code == 200, added.text
    added_lines = {line["sku_id"]: line for line in added.json()["lines"]}
    assert len(added_lines) == 2
    assert added_lines[sku_new]["book_qty"] == 25
    assert added_lines[sku_new]["counted_qty"] == 24
    assert added_lines[sku_seeded]["counted_qty"] is None

    # 同请求重复 sku_id → 422
    dup_sku = await _put_count_lines(
        client,
        auth,
        count_id,
        [
            {"sku_id": sku_new, "counted_qty": 20},
            {"sku_id": sku_new, "counted_qty": 21},
        ],
    )
    assert dup_sku.status_code == 422
    assert dup_sku.json()["code"] == "VALIDATION_ERROR"
    assert dup_sku.json()["message"] == "盘点明细 SKU 重复"
    after_dup = await client.get(f"/api/v1/stock-counts/{count_id}", headers=auth)
    after_dup_lines = {line["sku_id"]: line for line in after_dup.json()["lines"]}
    assert after_dup_lines[sku_new]["counted_qty"] == 24

    # 再次 PUT 更新已有明细
    updated = await _put_count_lines(
        client, auth, count_id, [{"sku_id": sku_new, "counted_qty": 22}]
    )
    assert updated.status_code == 200
    updated_lines = {line["sku_id"]: line for line in updated.json()["lines"]}
    assert updated_lines[sku_new]["counted_qty"] == 22
    assert updated_lines[sku_new]["book_qty"] == 25

    completed = await _count_transition(client, auth, count_id, "complete")
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"

    # counted_qty 为 None 的明细不动库存
    bal_seeded = await _balance(client, auth, wh["id"], sku_seeded)
    assert bal_seeded is not None
    assert bal_seeded["on_hand"] == 40
    ledgers_seeded = await _ledgers(client, auth, wh["id"], sku_seeded)
    assert [item for item in ledgers_seeded if item["change_type"] == "count_adjust"] == []

    bal_new = await _balance(client, auth, wh["id"], sku_new)
    assert bal_new is not None
    assert bal_new["on_hand"] == 22

    # completed 后再 complete / cancel → 409
    assert (await _count_transition(client, auth, count_id, "complete")).status_code == 409
    assert (await _count_transition(client, auth, count_id, "cancel")).status_code == 409

    # counting 状态可 cancel；cancelled 后不可再流转
    second = await _create_count(client, auth, wh["id"])
    assert second.status_code == 201
    second_id = second.json()["id"]
    assert (await _count_transition(client, auth, second_id, "start")).status_code == 200
    cancelled = await _count_transition(client, auth, second_id, "cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (await _count_transition(client, auth, second_id, "complete")).status_code == 409

    # 未知 action 422
    bad_action = await client.post(
        f"/api/v1/stock-counts/{count_id}/transitions",
        json={"action": "ship"},
        headers=auth,
    )
    assert bad_action.status_code == 422

    # 仓不存在 / 跨租户 → 404
    tenant_b = uuid4()
    auth_b = make_auth(tenant_b)
    assert (await _create_count(client, auth, str(uuid4()))).status_code == 404
    assert (await _create_count(client, auth_b, wh["id"])).status_code == 404
    assert (
        await client.get(f"/api/v1/stock-counts/{count_id}", headers=auth_b)
    ).status_code == 404
    assert (
        await _put_count_lines(client, auth_b, count_id, [{"sku_id": sku_new, "counted_qty": 1}])
    ).status_code == 404
    assert (
        await _count_transition(client, auth_b, count_id, "cancel")
    ).status_code == 404
    assert (await client.get("/api/v1/stock-counts", headers=auth_b)).json()["total"] == 0

    # 盘点调整导致 available 为负 → 409 整单回滚，单据仍 counting
    sku_locked = str(uuid4())
    await _inbound(client, auth, wh["id"], sku_locked, 10)
    async with session_factory() as s:
        await set_tenant(s, tenant_id)
        await s.execute(
            text(
                "UPDATE supply.inventory_balance SET available = 5, reserved = 5 "
                "WHERE tenant_id = :t AND warehouse_id = :w AND sku_id = :k"
            ),
            {"t": tenant_id, "w": wh["id"], "k": sku_locked},
        )
        await s.commit()
    third = await _create_count(client, auth, wh["id"])
    assert third.status_code == 201
    third_id = third.json()["id"]
    assert (await _count_transition(client, auth, third_id, "start")).status_code == 200
    zeroed = await _put_count_lines(
        client, auth, third_id, [{"sku_id": sku_locked, "counted_qty": 0}]
    )
    assert zeroed.status_code == 200
    blocked = await _count_transition(client, auth, third_id, "complete")
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "CONFLICT"
    third_detail = await client.get(f"/api/v1/stock-counts/{third_id}", headers=auth)
    assert third_detail.json()["status"] == "counting"
    bal_locked = await _balance(client, auth, wh["id"], sku_locked)
    assert bal_locked is not None
    assert bal_locked["on_hand"] == 10


async def test_transfers_counts_require_write_permission_403(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    read_only = make_auth(tenant_id, ("supply:read",))
    no_perm = make_auth(tenant_id, ("product:read",))
    wh_1 = await _make_warehouse(client, auth, "一号仓")
    wh_2 = await _make_warehouse(client, auth, "二号仓")
    sku = str(uuid4())

    transfer_resp = await _create_transfer(
        client, auth, wh_1["id"], wh_2["id"], [{"sku_id": sku, "qty": 1}]
    )
    assert transfer_resp.status_code == 201
    transfer_id = transfer_resp.json()["id"]
    count_resp = await _create_count(client, auth, wh_1["id"])
    assert count_resp.status_code == 201
    count_id = count_resp.json()["id"]

    forbidden_writes = [
        await _create_transfer(
            client, read_only, wh_1["id"], wh_2["id"], [{"sku_id": sku, "qty": 1}]
        ),
        await _transfer_transition(client, read_only, transfer_id, "cancel"),
        await _create_count(client, read_only, wh_1["id"]),
        await _put_count_lines(
            client, read_only, count_id, [{"sku_id": sku, "counted_qty": 1}]
        ),
        await _count_transition(client, read_only, count_id, "start"),
    ]
    for resp in forbidden_writes:
        assert resp.status_code == 403
        assert resp.json()["code"] == "PERMISSION_DENIED"

    # 只读权限可读列表与详情
    for resp in (
        await client.get("/api/v1/stock-transfers", headers=read_only),
        await client.get(f"/api/v1/stock-transfers/{transfer_id}", headers=read_only),
        await client.get("/api/v1/stock-counts", headers=read_only),
        await client.get(f"/api/v1/stock-counts/{count_id}", headers=read_only),
    ):
        assert resp.status_code == 200

    # 无 supply 权限：读接口也 403
    for resp in (
        await client.get("/api/v1/stock-transfers", headers=no_perm),
        await client.get(f"/api/v1/stock-transfers/{transfer_id}", headers=no_perm),
        await client.get("/api/v1/stock-counts", headers=no_perm),
        await client.get(f"/api/v1/stock-counts/{count_id}", headers=no_perm),
    ):
        assert resp.status_code == 403
        assert resp.json()["code"] == "PERMISSION_DENIED"
