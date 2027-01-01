from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def _create_channel(
    client: AsyncClient,
    auth: dict[str, str],
    *,
    name: str = "美森快船",
    carrier: str = "Matson",
    type_: str = "first_leg",
    status: str = "active",
) -> Any:
    return await client.post(
        "/api/v1/logistics-channels",
        json={"name": name, "carrier": carrier, "type": type_, "status": status},
        headers=auth,
    )


async def _create_shipment(
    client: AsyncClient,
    auth: dict[str, str],
    *,
    shipment_no: str,
    channel_id: str,
    items: list[dict[str, Any]],
    **extra: Any,
) -> Any:
    payload: dict[str, Any] = {
        "shipment_no": shipment_no,
        "channel_id": channel_id,
        "items": items,
    }
    payload.update(extra)
    return await client.post("/api/v1/shipments", json=payload, headers=auth)


async def _transition(
    client: AsyncClient,
    auth: dict[str, str],
    shipment_id: str,
    action: str,
    description: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"action": action}
    if description is not None:
        payload["description"] = description
    return await client.post(
        f"/api/v1/shipments/{shipment_id}/transitions", json=payload, headers=auth
    )


async def test_logistics_channel_crud_and_duplicate_409(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)

    created = await _create_channel(client, auth_a)
    assert created.status_code == 201, created.text
    channel = created.json()
    assert channel["name"] == "美森快船"
    assert channel["carrier"] == "Matson"
    assert channel["type"] == "first_leg"
    assert channel["status"] == "active"
    channel_id = channel["id"]

    duplicate = await _create_channel(client, auth_a)
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"

    second = await _create_channel(
        client, auth_a, name="云途专线", carrier="YunExpress", type_="express", status="disabled"
    )
    assert second.status_code == 201, second.text
    second_id = second.json()["id"]

    all_list = await client.get("/api/v1/logistics-channels", headers=auth_a)
    assert all_list.status_code == 200
    all_body = all_list.json()
    assert all_body["total"] == 2
    assert all_body["page"] == 1 and all_body["page_size"] == 20

    by_type = await client.get(
        "/api/v1/logistics-channels", params={"type": "first_leg"}, headers=auth_a
    )
    assert by_type.status_code == 200
    assert by_type.json()["total"] == 1
    assert by_type.json()["items"][0]["id"] == channel_id

    by_status = await client.get(
        "/api/v1/logistics-channels", params={"status": "disabled"}, headers=auth_a
    )
    assert by_status.status_code == 200
    assert by_status.json()["total"] == 1
    assert by_status.json()["items"][0]["id"] == second_id

    paged = await client.get(
        "/api/v1/logistics-channels", params={"page": 2, "page_size": 1}, headers=auth_a
    )
    assert paged.status_code == 200
    assert paged.json()["total"] == 2
    assert len(paged.json()["items"]) == 1
    assert paged.json()["page"] == 2 and paged.json()["page_size"] == 1

    patched = await client.patch(
        f"/api/v1/logistics-channels/{channel_id}",
        json={
            "name": "美森快船-改",
            "carrier": "Matson-2",
            "type": "last_mile",
            "status": "disabled",
        },
        headers=auth_a,
    )
    assert patched.status_code == 200, patched.text
    patched_body = patched.json()
    assert patched_body["name"] == "美森快船-改"
    assert patched_body["carrier"] == "Matson-2"
    assert patched_body["type"] == "last_mile"
    assert patched_body["status"] == "disabled"

    conflict = await client.patch(
        f"/api/v1/logistics-channels/{channel_id}", json={"name": "云途专线"}, headers=auth_a
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "CONFLICT"

    for bad in ({"name": None}, {"name": ""}, {"carrier": None}, {"carrier": ""}):
        resp = await client.patch(
            f"/api/v1/logistics-channels/{channel_id}", json=bad, headers=auth_a
        )
        assert resp.status_code == 422, f"{bad} -> {resp.status_code}"

    cross = await client.patch(
        f"/api/v1/logistics-channels/{channel_id}", json={"name": "越权改名"}, headers=auth_b
    )
    assert cross.status_code == 404
    assert cross.json()["code"] == "NOT_FOUND"
    missing = await client.patch(
        f"/api/v1/logistics-channels/{uuid4()}", json={"name": "不存在"}, headers=auth_a
    )
    assert missing.status_code == 404

    b_list = await client.get("/api/v1/logistics-channels", headers=auth_b)
    assert b_list.status_code == 200
    assert b_list.json()["total"] == 0

    read_only = make_auth(tenant_a, ("supply:read",))
    forbidden = await _create_channel(client, read_only, name="只读渠道")
    assert forbidden.status_code == 403


async def test_shipment_full_flow_pack_deliver_and_cost(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    channel_resp = await _create_channel(client, auth)
    assert channel_resp.status_code == 201, channel_resp.text
    channel_id = channel_resp.json()["id"]
    sku1, sku2 = str(uuid4()), str(uuid4())

    created = await _create_shipment(
        client,
        auth,
        shipment_no="SH-001",
        channel_id=channel_id,
        items=[{"sku_id": sku1, "planned_qty": 10}, {"sku_id": sku2, "planned_qty": 5}],
    )
    assert created.status_code == 201, created.text
    shipment = created.json()
    shipment_id = shipment["id"]
    assert shipment["status"] == "planned"
    assert shipment["shipment_no"] == "SH-001"
    assert shipment["channel_id"] == channel_id
    assert shipment["ref_type"] == "manual"
    assert shipment["currency"] == "CNY"
    assert Decimal(shipment["cost"]) == Decimal("0")
    assert len(shipment["items"]) == 2
    assert all(item["packed_qty"] == 0 for item in shipment["items"])
    item_by_sku = {item["sku_id"]: item for item in shipment["items"]}
    assert item_by_sku[sku1]["planned_qty"] == 10
    assert item_by_sku[sku2]["planned_qty"] == 5
    assert len(shipment["tracking_events"]) == 1
    assert shipment["tracking_events"][0]["description"] == "创建物流单"

    pack = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={
            "items": [
                {"item_id": item_by_sku[sku1]["id"], "packed_qty": 6, "carton_no": "C1"},
                {"item_id": item_by_sku[sku2]["id"], "packed_qty": 0},
            ]
        },
        headers=auth,
    )
    assert pack.status_code == 200, pack.text
    packed = pack.json()
    assert packed["status"] == "packing"
    packed_by_sku = {item["sku_id"]: item for item in packed["items"]}
    assert packed_by_sku[sku1]["packed_qty"] == 6
    assert packed_by_sku[sku1]["carton_no"] == "C1"
    assert packed_by_sku[sku2]["packed_qty"] == 0

    updated = await client.patch(
        f"/api/v1/shipments/{shipment_id}",
        json={"tracking_no": "TRK-888", "cost": "128.5", "currency": "USD"},
        headers=auth,
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    assert updated_body["tracking_no"] == "TRK-888"
    assert Decimal(updated_body["cost"]) == Decimal("128.5")
    assert updated_body["currency"] == "USD"

    shipped = await _transition(client, auth, shipment_id, "ship")
    assert shipped.status_code == 200, shipped.text
    assert shipped.json()["status"] == "shipped"

    in_transit = await _transition(client, auth, shipment_id, "start_transit", "货物已离港")
    assert in_transit.status_code == 200, in_transit.text
    assert in_transit.json()["status"] == "in_transit"

    manual_event = await client.post(
        f"/api/v1/shipments/{shipment_id}/tracking-events",
        json={"description": "到达洛杉矶港", "location": "Los Angeles"},
        headers=auth,
    )
    assert manual_event.status_code == 201, manual_event.text
    event_body = manual_event.json()
    assert event_body["shipment_id"] == shipment_id
    assert event_body["description"] == "到达洛杉矶港"
    assert event_body["location"] == "Los Angeles"
    assert event_body["happened_at"]
    UUID(event_body["id"])

    delivered = await _transition(client, auth, shipment_id, "deliver")
    assert delivered.status_code == 200, delivered.text
    assert delivered.json()["status"] == "delivered"

    detail = await client.get(f"/api/v1/shipments/{shipment_id}", headers=auth)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["status"] == "delivered"
    assert body["tracking_no"] == "TRK-888"
    assert Decimal(body["cost"]) == Decimal("128.5")
    assert body["currency"] == "USD"
    assert body["ref_type"] == "manual"
    assert {item["sku_id"]: item["packed_qty"] for item in body["items"]} == {
        sku1: 6,
        sku2: 0,
    }
    events = body["tracking_events"]
    assert [event["description"] for event in events] == [
        "创建物流单",
        "物流状态变更为 shipped",
        "货物已离港",
        "到达洛杉矶港",
        "物流状态变更为 delivered",
    ]
    happened = [event["happened_at"] for event in events]
    assert happened == sorted(happened)
    assert events[3]["location"] == "Los Angeles"

    listed = await client.get(
        "/api/v1/shipments",
        params={"channel_id": channel_id, "status": "delivered"},
        headers=auth,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == shipment_id
    empty = await client.get("/api/v1/shipments", params={"status": "planned"}, headers=auth)
    assert empty.status_code == 200
    assert empty.json()["total"] == 0


async def test_shipment_invalid_transitions_and_pack_guards(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    channel_id = (await _create_channel(client, auth)).json()["id"]
    sku1, sku2, other_sku = str(uuid4()), str(uuid4()), str(uuid4())

    created = await _create_shipment(
        client,
        auth,
        shipment_no="SH-GUARD-1",
        channel_id=channel_id,
        items=[{"sku_id": sku1, "planned_qty": 10}, {"sku_id": sku2, "planned_qty": 5}],
    )
    assert created.status_code == 201, created.text
    shipment = created.json()
    shipment_id = shipment["id"]
    item1 = next(item for item in shipment["items"] if item["sku_id"] == sku1)
    other = await _create_shipment(
        client,
        auth,
        shipment_no="SH-GUARD-2",
        channel_id=channel_id,
        items=[{"sku_id": other_sku, "planned_qty": 3}],
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]
    other_item_id = other.json()["items"][0]["id"]

    unboxed = await _transition(client, auth, shipment_id, "ship")
    assert unboxed.status_code == 409
    assert unboxed.json()["code"] == "CONFLICT"
    for action in ("start_transit", "deliver"):
        resp = await _transition(client, auth, shipment_id, action)
        assert resp.status_code == 409

    for bad in ({"cost": None}, {"currency": None}):
        resp = await client.patch(f"/api/v1/shipments/{shipment_id}", json=bad, headers=auth)
        assert resp.status_code == 422
        assert "detail" in resp.json()
    cleared = await client.patch(
        f"/api/v1/shipments/{shipment_id}", json={"tracking_no": None}, headers=auth
    )
    assert cleared.status_code == 200
    assert cleared.json()["tracking_no"] is None

    exceed = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={"items": [{"item_id": item1["id"], "packed_qty": 11}]},
        headers=auth,
    )
    assert exceed.status_code == 422
    assert exceed.json()["code"] == "VALIDATION_ERROR"
    assert exceed.json()["message"] == "装箱数量不能超过计划数量"
    unchanged = await client.get(f"/api/v1/shipments/{shipment_id}", headers=auth)
    assert unchanged.json()["status"] == "planned"
    unchanged_item = next(i for i in unchanged.json()["items"] if i["id"] == item1["id"])
    assert unchanged_item["packed_qty"] == 0

    duplicate = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={
            "items": [
                {"item_id": item1["id"], "packed_qty": 1},
                {"item_id": item1["id"], "packed_qty": 2},
            ]
        },
        headers=auth,
    )
    assert duplicate.status_code == 422

    foreign = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={"items": [{"item_id": other_item_id, "packed_qty": 1}]},
        headers=auth,
    )
    assert foreign.status_code == 404

    packed = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={"items": [{"item_id": item1["id"], "packed_qty": 10, "carton_no": "C1"}]},
        headers=auth,
    )
    assert packed.status_code == 200
    assert packed.json()["status"] == "packing"
    shipped = await _transition(client, auth, shipment_id, "ship")
    assert shipped.status_code == 200
    assert shipped.json()["status"] == "shipped"

    late_pack = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={"items": [{"item_id": item1["id"], "packed_qty": 1}]},
        headers=auth,
    )
    assert late_pack.status_code == 409

    direct_deliver = await _transition(client, auth, shipment_id, "deliver")
    assert direct_deliver.status_code == 409

    transit = await _transition(client, auth, shipment_id, "start_transit")
    assert transit.status_code == 200
    assert transit.json()["status"] == "in_transit"

    cancel_transit = await _transition(client, auth, shipment_id, "cancel")
    assert cancel_transit.status_code == 409

    delivered = await _transition(client, auth, shipment_id, "deliver")
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "delivered"

    patch_delivered = await client.patch(
        f"/api/v1/shipments/{shipment_id}", json={"cost": "10"}, headers=auth
    )
    assert patch_delivered.status_code == 409
    event_delivered = await client.post(
        f"/api/v1/shipments/{shipment_id}/tracking-events",
        json={"description": "已签收"},
        headers=auth,
    )
    assert event_delivered.status_code == 409
    for action in ("ship", "start_transit", "deliver", "cancel"):
        resp = await _transition(client, auth, shipment_id, action)
        assert resp.status_code == 409

    pack2 = await client.post(
        f"/api/v1/shipments/{other_id}/pack",
        json={"items": [{"item_id": other_item_id, "packed_qty": 3}]},
        headers=auth,
    )
    assert pack2.status_code == 200
    ship2 = await _transition(client, auth, other_id, "ship")
    assert ship2.status_code == 200
    cancel2 = await _transition(client, auth, other_id, "cancel", "客户取消")
    assert cancel2.status_code == 200, cancel2.text
    cancel2_body = cancel2.json()
    assert cancel2_body["status"] == "cancelled"
    assert cancel2_body["tracking_events"][-1]["description"] == "客户取消"
    for action in ("ship", "start_transit", "deliver", "cancel"):
        resp = await _transition(client, auth, other_id, action)
        assert resp.status_code == 409
    patch_cancelled = await client.patch(
        f"/api/v1/shipments/{other_id}", json={"cost": "10"}, headers=auth
    )
    assert patch_cancelled.status_code == 409
    event_cancelled = await client.post(
        f"/api/v1/shipments/{other_id}/tracking-events",
        json={"description": "取消后加轨迹"},
        headers=auth,
    )
    assert event_cancelled.status_code == 409


async def test_shipment_channel_disabled_409_and_cross_tenant_404(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)
    channel_a = (await _create_channel(client, auth_a)).json()["id"]
    disabled = await client.patch(
        f"/api/v1/logistics-channels/{channel_a}", json={"status": "disabled"}, headers=auth_a
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"

    sku = str(uuid4())
    blocked = await _create_shipment(
        client,
        auth_a,
        shipment_no="SH-DISABLED",
        channel_id=channel_a,
        items=[{"sku_id": sku, "planned_qty": 1}],
    )
    assert blocked.status_code == 409
    assert blocked.json()["message"] == "物流渠道已停用"

    channel_b = (await _create_channel(client, auth_b, name="B渠道")).json()["id"]
    cross_create = await _create_shipment(
        client,
        auth_a,
        shipment_no="SH-CROSS-CHANNEL",
        channel_id=channel_b,
        items=[{"sku_id": sku, "planned_qty": 1}],
    )
    assert cross_create.status_code == 404

    created_b = await _create_shipment(
        client,
        auth_b,
        shipment_no="SH-B-1",
        channel_id=channel_b,
        items=[{"sku_id": sku, "planned_qty": 2}],
    )
    assert created_b.status_code == 201, created_b.text
    shipment_b = created_b.json()
    shipment_b_id = shipment_b["id"]
    item_b_id = shipment_b["items"][0]["id"]

    dup = await _create_shipment(
        client,
        auth_b,
        shipment_no="SH-B-1",
        channel_id=channel_b,
        items=[{"sku_id": sku, "planned_qty": 1}],
    )
    assert dup.status_code == 409

    missing_sku = str(uuid4())
    mock_sku_resolve.missing_ids.add(missing_sku)
    missing = await _create_shipment(
        client,
        auth_b,
        shipment_no="SH-MISSING-SKU",
        channel_id=channel_b,
        items=[{"sku_id": missing_sku, "planned_qty": 1}],
    )
    assert missing.status_code == 404

    cross_get = await client.get(f"/api/v1/shipments/{shipment_b_id}", headers=auth_a)
    assert cross_get.status_code == 404
    cross_transition = await _transition(client, auth_a, shipment_b_id, "ship")
    assert cross_transition.status_code == 404
    cross_pack = await client.post(
        f"/api/v1/shipments/{shipment_b_id}/pack",
        json={"items": [{"item_id": item_b_id, "packed_qty": 1}]},
        headers=auth_a,
    )
    assert cross_pack.status_code == 404
    cross_patch = await client.patch(
        f"/api/v1/shipments/{shipment_b_id}", json={"cost": "1"}, headers=auth_a
    )
    assert cross_patch.status_code == 404
    cross_event = await client.post(
        f"/api/v1/shipments/{shipment_b_id}/tracking-events",
        json={"description": "越权轨迹"},
        headers=auth_a,
    )
    assert cross_event.status_code == 404

    a_list = await client.get("/api/v1/shipments", headers=auth_a)
    assert a_list.status_code == 200
    assert a_list.json()["total"] == 0


async def test_logistics_write_permission_403(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    read_auth = make_auth(tenant_id, ("supply:read",))
    fake_id = str(uuid4())

    channels = await client.get("/api/v1/logistics-channels", headers=read_auth)
    assert channels.status_code == 200
    shipments = await client.get("/api/v1/shipments", headers=read_auth)
    assert shipments.status_code == 200

    forbidden = [
        await client.post(
            "/api/v1/logistics-channels",
            json={"name": "只读渠道", "carrier": "X", "type": "express"},
            headers=read_auth,
        ),
        await client.patch(
            f"/api/v1/logistics-channels/{fake_id}",
            json={"name": "只读改名"},
            headers=read_auth,
        ),
        await client.post(
            "/api/v1/shipments",
            json={
                "shipment_no": "SH-READ-1",
                "channel_id": fake_id,
                "items": [{"sku_id": fake_id, "planned_qty": 1}],
            },
            headers=read_auth,
        ),
        await client.patch(
            f"/api/v1/shipments/{fake_id}", json={"cost": "1"}, headers=read_auth
        ),
        await client.post(
            f"/api/v1/shipments/{fake_id}/pack",
            json={"items": [{"item_id": fake_id, "packed_qty": 1}]},
            headers=read_auth,
        ),
        await client.post(
            f"/api/v1/shipments/{fake_id}/transitions",
            json={"action": "ship"},
            headers=read_auth,
        ),
        await client.post(
            f"/api/v1/shipments/{fake_id}/tracking-events",
            json={"description": "越权"},
            headers=read_auth,
        ),
    ]
    for resp in forbidden:
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == "PERMISSION_DENIED"


async def test_shipment_writes_acquire_advisory_lock(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any, monkeypatch: Any
) -> None:
    """PATCH / pack / transitions / tracking-events 均先取同一物流单的 advisory lock。"""
    from lms_supply.api import logistics

    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    channel_id = (await _create_channel(client, auth)).json()["id"]
    sku = str(uuid4())
    created = await _create_shipment(
        client,
        auth,
        shipment_no="SH-LOCK-1",
        channel_id=channel_id,
        items=[{"sku_id": sku, "planned_qty": 2}],
    )
    assert created.status_code == 201, created.text
    shipment = created.json()
    shipment_id = shipment["id"]
    item_id = shipment["items"][0]["id"]

    calls: list[tuple[UUID, UUID]] = []
    original = logistics._lock_shipment

    async def _recording_lock(
        session: AsyncSession, *, tenant_id: UUID, shipment_id: UUID
    ) -> None:
        calls.append((tenant_id, shipment_id))
        await original(session, tenant_id=tenant_id, shipment_id=shipment_id)

    monkeypatch.setattr(logistics, "_lock_shipment", _recording_lock)

    patched = await client.patch(
        f"/api/v1/shipments/{shipment_id}", json={"cost": "12.5"}, headers=auth
    )
    assert patched.status_code == 200, patched.text
    packed = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={"items": [{"item_id": item_id, "packed_qty": 1}]},
        headers=auth,
    )
    assert packed.status_code == 200, packed.text
    event = await client.post(
        f"/api/v1/shipments/{shipment_id}/tracking-events",
        json={"description": "已揽收"},
        headers=auth,
    )
    assert event.status_code == 201, event.text
    shipped = await _transition(client, auth, shipment_id, "ship")
    assert shipped.status_code == 200, shipped.text

    expected = (tenant_id, UUID(shipment_id))
    assert calls == [expected, expected, expected, expected]


async def test_shipment_concurrent_ship_applies_once(
    client: AsyncClient,
    make_auth: Any,
    mock_sku_resolve: Any,
    monkeypatch: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """并发重复 ship：第二个请求阻塞在物流单 advisory lock，锁释放后读到 shipped 返回 409。"""
    from lms_supply.api import logistics

    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    channel_id = (await _create_channel(client, auth)).json()["id"]
    sku = str(uuid4())
    created = await _create_shipment(
        client,
        auth,
        shipment_no="SH-RACE-1",
        channel_id=channel_id,
        items=[{"sku_id": sku, "planned_qty": 3}],
    )
    assert created.status_code == 201, created.text
    shipment_id = created.json()["id"]
    item_id = created.json()["items"][0]["id"]
    pack = await client.post(
        f"/api/v1/shipments/{shipment_id}/pack",
        json={"items": [{"item_id": item_id, "packed_qty": 3}]},
        headers=auth,
    )
    assert pack.status_code == 200, pack.text

    entered = asyncio.Event()
    release = asyncio.Event()
    original_load = logistics._load_shipment
    paused = False

    async def _pausing_load(
        session: AsyncSession, *, tenant_id: UUID, shipment_id: UUID
    ) -> Any:
        nonlocal paused
        shipment = await original_load(session, tenant_id=tenant_id, shipment_id=shipment_id)
        if not paused:
            paused = True
            entered.set()
            await release.wait()
        return shipment

    monkeypatch.setattr(logistics, "_load_shipment", _pausing_load)

    first = asyncio.create_task(_transition(client, auth, shipment_id, "ship"))
    second: asyncio.Task[Any] | None = None
    wait_error: Exception | None = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        second = asyncio.create_task(_transition(client, auth, shipment_id, "ship"))
        # 轮询 pg_locks：第二个请求应阻塞在未授予的 advisory 锁上（无锁实现会直接完成）
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5
        observed_waiter = False
        while loop.time() < deadline:
            async with session_factory() as probe:
                waiting = (
                    await probe.execute(
                        text(
                            "SELECT EXISTS (SELECT 1 FROM pg_locks "
                            "WHERE locktype = 'advisory' AND NOT granted)"
                        )
                    )
                ).scalar_one()
            if waiting:
                observed_waiter = True
                break
            if second.done():
                break
            await asyncio.sleep(0.01)
        if not observed_waiter:
            wait_error = AssertionError("第二个 ship 请求未阻塞在物流单 advisory lock 上")
    finally:
        release.set()
    first_resp = await first
    second_resp = await second if second is not None else None
    if wait_error is not None:
        raise wait_error
    assert first_resp.status_code == 200, first_resp.text
    assert first_resp.json()["status"] == "shipped"
    assert second_resp is not None
    assert second_resp.status_code == 409, second_resp.text
    assert second_resp.json()["code"] == "CONFLICT"

    detail = await client.get(f"/api/v1/shipments/{shipment_id}", headers=auth)
    assert detail.status_code == 200
    assert detail.json()["status"] == "shipped"
    shipped_events = [
        event
        for event in detail.json()["tracking_events"]
        if event["description"] == "物流状态变更为 shipped"
    ]
    assert len(shipped_events) == 1
