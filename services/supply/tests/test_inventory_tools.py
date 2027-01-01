from __future__ import annotations

from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

from httpx import AsyncClient
from lms_shared.db import set_tenant
from lms_supply.errors import SupplyUpstreamError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def _make_warehouse(
    client: AsyncClient, auth: dict[str, str], name: str, type_: str = "self"
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/warehouses", json={"name": name, "type": type_}, headers=auth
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


async def _set_safety_stock(
    client: AsyncClient, auth: dict[str, str], warehouse_id: str, sku_id: str, safety_stock: int
) -> None:
    resp = await client.put(
        "/api/v1/inventory-balances/safety-stock",
        json={
            "warehouse_id": warehouse_id,
            "sku_id": sku_id,
            "safety_stock": safety_stock,
        },
        headers=auth,
    )
    assert resp.status_code == 200, resp.text


async def test_opening_import_partial_success_and_counts_reconcile(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)
    wh_a1 = await _make_warehouse(client, auth_a, "期初仓A1")
    wh_a2 = await _make_warehouse(client, auth_a, "期初仓A2")
    wh_b = await _make_warehouse(client, auth_b, "他租户仓")
    mock_sku_resolve.missing_codes.add("SKU-MISSING")

    resp = await client.post(
        "/api/v1/inventory-opening-imports",
        json={
            "import_key": "opening-001",
            "rows": [
                {"warehouse_name": "期初仓A1", "sku_code": "SKU-A", "qty": 10},
                {"warehouse_name": "期初仓A2", "sku_code": "SKU-B", "qty": 20},
                {"warehouse_name": "他租户仓", "sku_code": "SKU-A", "qty": 5},
                {"warehouse_name": "期初仓A1", "sku_code": "SKU-MISSING", "qty": 5},
                {"warehouse_name": "期初仓A1", "sku_code": "SKU-A", "qty": 0},
            ],
        },
        headers=auth_a,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["import_key"] == "opening-001"
    assert body["total"] == 5
    assert body["succeeded"] == 2
    assert body["failed"] == 3
    assert body["succeeded"] + body["failed"] == body["total"]
    UUID(body["import_id"])
    failures = body["failures"]
    assert [item["row"] for item in failures] == [3, 4, 5]
    assert all(item["reason"] for item in failures)
    assert failures[0]["reason"] == "仓库不存在或已停用"
    assert failures[1]["reason"] == "SKU 不存在"
    assert failures[2]["reason"] == "数量必须大于 0"
    # 响应中不得出现跨租户仓库数据
    assert wh_b["id"] not in resp.text

    sku_a = str(uuid5(NAMESPACE_DNS, f"{tenant_a}:SKU-A"))
    sku_b = str(uuid5(NAMESPACE_DNS, f"{tenant_a}:SKU-B"))
    for warehouse_id, sku_id, qty in ((wh_a1["id"], sku_a, 10), (wh_a2["id"], sku_b, 20)):
        balances = await client.get(
            "/api/v1/inventory-balances",
            params={"warehouse_id": warehouse_id, "sku_id": sku_id},
            headers=auth_a,
        )
        assert balances.status_code == 200
        data = balances.json()
        assert data["total"] == 1
        assert data["items"][0]["on_hand"] == qty
        assert data["items"][0]["available"] == qty

        ledger = await client.get(
            "/api/v1/inventory-ledger",
            params={"warehouse_id": warehouse_id, "sku_id": sku_id},
            headers=auth_a,
        )
        assert ledger.status_code == 200
        entries = ledger.json()["items"]
        assert len(entries) == 1
        assert entries[0]["change_type"] == "opening"
        assert entries[0]["ref_type"] == "opening_import"
        assert entries[0]["qty_delta"] == qty
        assert entries[0]["before_qty"] == 0
        assert entries[0]["after_qty"] == qty

    # 他租户看不到任何库存
    b_balances = await client.get("/api/v1/inventory-balances", headers=auth_b)
    assert b_balances.status_code == 200
    assert b_balances.json()["total"] == 0


async def test_opening_import_idempotent_and_upstream_failure_atomic(
    client: AsyncClient,
    make_auth: Any,
    mock_sku_resolve: Any,
    monkeypatch: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    wh = await _make_warehouse(client, auth, "幂等仓")

    first = await client.post(
        "/api/v1/inventory-opening-imports",
        json={
            "import_key": "idem-001",
            "rows": [{"warehouse_name": "幂等仓", "sku_code": "SKU-A", "qty": 10}],
        },
        headers=auth,
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["succeeded"] == 1
    assert first_body["failed"] == 0
    assert mock_sku_resolve.calls == 1

    # 同 import_key 第二次调用（qty 不同）：返回首次记录，不再调 product、不再加库存
    second = await client.post(
        "/api/v1/inventory-opening-imports",
        json={
            "import_key": "idem-001",
            "rows": [{"warehouse_name": "幂等仓", "sku_code": "SKU-A", "qty": 99}],
        },
        headers=auth,
    )
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["import_id"] == first_body["import_id"]
    assert second_body["total"] == first_body["total"] == 1
    assert second_body["succeeded"] == 1
    assert second_body["failed"] == 0
    assert mock_sku_resolve.calls == 1

    balances = await client.get(
        "/api/v1/inventory-balances", params={"warehouse_id": wh["id"]}, headers=auth
    )
    assert balances.status_code == 200
    data = balances.json()
    assert data["total"] == 1
    assert data["items"][0]["on_hand"] == 10

    # product 内部接口不可用 → 整单 502，库存与导入记录均未新增
    async def _boom(codes: list[str], *, tenant_id: UUID) -> tuple[dict[str, UUID], list[str]]:
        raise SupplyUpstreamError("商品服务不可用")

    monkeypatch.setattr("lms_supply.api.inventory_tools.resolve_skus_batch", _boom)
    failed = await client.post(
        "/api/v1/inventory-opening-imports",
        json={
            "import_key": "upstream-fail-001",
            "rows": [{"warehouse_name": "幂等仓", "sku_code": "SKU-B", "qty": 7}],
        },
        headers=auth,
    )
    assert failed.status_code == 502, failed.text
    assert failed.json()["code"] == "UPSTREAM_ERROR"

    balances_after = await client.get(
        "/api/v1/inventory-balances", params={"warehouse_id": wh["id"]}, headers=auth
    )
    assert balances_after.json()["total"] == 1
    assert balances_after.json()["items"][0]["on_hand"] == 10

    ledger_after = await client.get("/api/v1/inventory-ledger", headers=auth)
    assert ledger_after.json()["total"] == 1

    async with session_factory() as session:
        await set_tenant(session, tenant_id)
        import_count = (
            await session.execute(text("SELECT count(*) FROM supply.inventory_opening_import"))
        ).scalar_one()
    assert import_count == 1


async def test_opening_import_concurrent_same_key_returns_existing_record(
    client: AsyncClient,
    make_auth: Any,
    mock_sku_resolve: Any,
    monkeypatch: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """并发同 import_key：commit 冲突回滚后重设租户上下文再回查，返回已存记录而非 500。"""
    from lms_supply.api import inventory_tools
    from lms_supply.models import InventoryOpeningImport

    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    await _make_warehouse(client, auth, "并发仓")
    winner_id: UUID | None = None
    original_apply = inventory_tools.apply_on_hand_change

    async def _apply_with_race(session: AsyncSession, **kwargs: Any) -> Any:
        nonlocal winner_id
        if winner_id is None:
            # 模拟并发请求：在前置查重之后、本请求提交之前写入并提交同 import_key 记录
            async with session_factory() as other:
                await set_tenant(other, tenant_id)
                winner = InventoryOpeningImport(
                    tenant_id=tenant_id,
                    import_key="race-open-001",
                    batch_id=uuid4(),
                    total=7,
                    succeeded=6,
                    failed=1,
                    failures=[],
                )
                other.add(winner)
                await other.commit()
                winner_id = winner.id
        return await original_apply(session, **kwargs)

    monkeypatch.setattr(inventory_tools, "apply_on_hand_change", _apply_with_race)
    resp = await client.post(
        "/api/v1/inventory-opening-imports",
        json={
            "import_key": "race-open-001",
            "rows": [{"warehouse_name": "并发仓", "sku_code": "SKU-RACE", "qty": 10}],
        },
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    assert winner_id is not None
    body = resp.json()
    assert body["import_id"] == str(winner_id)
    assert body["total"] == 7
    assert body["succeeded"] == 6
    assert body["failed"] == 1
    assert body["failures"] == []

    # 竞争失败方事务已回滚：不重复加库存、不残留流水与第二条导入记录
    balances = await client.get("/api/v1/inventory-balances", headers=auth)
    assert balances.status_code == 200
    assert balances.json()["total"] == 0
    ledger = await client.get("/api/v1/inventory-ledger", headers=auth)
    assert ledger.json()["total"] == 0
    async with session_factory() as session:
        await set_tenant(session, tenant_id)
        count = (
            await session.execute(text("SELECT count(*) FROM supply.inventory_opening_import"))
        ).scalar_one()
    assert count == 1


async def test_inventory_warnings_safety_stock_and_out_of_stock(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)
    wh_a = await _make_warehouse(client, auth_a, "预警仓")
    wh_b = await _make_warehouse(client, auth_b, "他人预警仓")
    sku1, sku2, sku3 = str(uuid4()), str(uuid4()), str(uuid4())

    # SKU1: 入 5 且安全库存 10 → 低于安全库存
    await _inbound(client, auth_a, wh_a["id"], sku1, 5)
    await _set_safety_stock(client, auth_a, wh_a["id"], sku1, 10)
    # SKU2: 建立余额行且可用为 0 → 缺货
    await _set_safety_stock(client, auth_a, wh_a["id"], sku2, 0)
    # SKU3: 入 20 且安全库存 10 → 不预警
    await _inbound(client, auth_a, wh_a["id"], sku3, 20)
    await _set_safety_stock(client, auth_a, wh_a["id"], sku3, 10)

    listed = await client.get("/api/v1/inventory-warnings", headers=auth_a)
    assert listed.status_code == 200, listed.text
    items = listed.json()
    by_sku = {item["sku_id"]: item for item in items}
    assert set(by_sku) == {sku1, sku2}
    assert by_sku[sku1]["warehouse_id"] == wh_a["id"]
    assert by_sku[sku1]["warning_type"] == "safety_stock"
    assert by_sku[sku1]["on_hand"] == 5
    assert by_sku[sku1]["available"] == 5
    assert by_sku[sku1]["safety_stock"] == 10
    assert by_sku[sku2]["warning_type"] == "out_of_stock"
    assert by_sku[sku2]["available"] == 0
    keys = [(item["warehouse_id"], item["sku_id"]) for item in items]
    assert keys == sorted(keys)

    out_only = await client.get(
        "/api/v1/inventory-warnings", params={"type": "out_of_stock"}, headers=auth_a
    )
    assert out_only.status_code == 200
    assert [item["sku_id"] for item in out_only.json()] == [sku2]

    safety_only = await client.get(
        "/api/v1/inventory-warnings", params={"type": "safety_stock"}, headers=auth_a
    )
    assert safety_only.status_code == 200
    assert [item["sku_id"] for item in safety_only.json()] == [sku1]

    by_warehouse = await client.get(
        "/api/v1/inventory-warnings", params={"warehouse_id": wh_a["id"]}, headers=auth_a
    )
    assert by_warehouse.status_code == 200
    assert len(by_warehouse.json()) == 2

    invalid_type = await client.get(
        "/api/v1/inventory-warnings", params={"type": "bogus"}, headers=auth_a
    )
    assert invalid_type.status_code == 422

    cross = await client.get(
        "/api/v1/inventory-warnings", params={"warehouse_id": wh_b["id"]}, headers=auth_a
    )
    assert cross.status_code == 404
    assert cross.json()["code"] == "NOT_FOUND"


async def test_inventory_reconciliation_records_diffs_and_isolation(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    auth_a, auth_b = make_auth(tenant_a), make_auth(tenant_b)
    wh_a = await _make_warehouse(client, auth_a, "对账仓")
    await _make_warehouse(client, auth_b, "他人对账仓")
    sku1, sku2 = str(uuid4()), str(uuid4())
    await _inbound(client, auth_a, wh_a["id"], sku1, 100)
    await _inbound(client, auth_a, wh_a["id"], sku2, 50)

    created = await client.post(
        "/api/v1/inventory-reconciliations",
        json={
            "warehouse_id": wh_a["id"],
            "items": [
                {"sku_id": sku1, "platform_qty": 90},
                {"sku_id": sku2, "platform_qty": 50},
            ],
        },
        headers=auth_a,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["warehouse_id"] == wh_a["id"]
    assert body["source"] == "platform"
    assert body["status"] == "completed"
    assert body["total"] == 2
    assert body["mismatched"] == 1
    items_by_sku = {item["sku_id"]: item for item in body["items"]}
    assert items_by_sku[sku1]["local_qty"] == 100
    assert items_by_sku[sku1]["platform_qty"] == 90
    assert items_by_sku[sku1]["diff_qty"] == -10
    assert items_by_sku[sku1]["status"] == "mismatched"
    assert items_by_sku[sku2]["local_qty"] == 50
    assert items_by_sku[sku2]["platform_qty"] == 50
    assert items_by_sku[sku2]["diff_qty"] == 0
    assert items_by_sku[sku2]["status"] == "matched"

    listed = await client.get(
        "/api/v1/inventory-reconciliations",
        params={"warehouse_id": wh_a["id"]},
        headers=auth_a,
    )
    assert listed.status_code == 200
    list_body = listed.json()
    assert list_body["total"] == 1
    assert list_body["page"] == 1 and list_body["page_size"] == 20
    assert list_body["items"][0]["id"] == body["id"]
    assert list_body["items"][0]["total"] == 2
    assert list_body["items"][0]["mismatched"] == 1

    detail = await client.get(f"/api/v1/inventory-reconciliations/{body['id']}", headers=auth_a)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["id"] == body["id"]
    assert detail_body["warehouse_id"] == body["warehouse_id"]
    assert detail_body["source"] == "platform"
    assert detail_body["status"] == "completed"
    assert detail_body["total"] == 2
    assert detail_body["mismatched"] == 1
    detail_by_sku = {item["sku_id"]: item for item in detail_body["items"]}
    assert detail_by_sku[sku1]["diff_qty"] == -10
    assert detail_by_sku[sku1]["status"] == "mismatched"
    assert detail_by_sku[sku2]["diff_qty"] == 0
    assert detail_by_sku[sku2]["status"] == "matched"

    # 同请求 SKU 重复 → 422
    duplicated = await client.post(
        "/api/v1/inventory-reconciliations",
        json={
            "warehouse_id": wh_a["id"],
            "items": [
                {"sku_id": sku1, "platform_qty": 1},
                {"sku_id": sku1, "platform_qty": 2},
            ],
        },
        headers=auth_a,
    )
    assert duplicated.status_code == 422
    assert duplicated.json()["code"] == "VALIDATION_ERROR"

    # 跨租户：详情 404、POST 他租户仓 404、列表为空
    cross_detail = await client.get(
        f"/api/v1/inventory-reconciliations/{body['id']}", headers=auth_b
    )
    assert cross_detail.status_code == 404
    cross_post = await client.post(
        "/api/v1/inventory-reconciliations",
        json={"warehouse_id": wh_a["id"], "items": [{"sku_id": sku1, "platform_qty": 1}]},
        headers=auth_b,
    )
    assert cross_post.status_code == 404
    b_list = await client.get("/api/v1/inventory-reconciliations", headers=auth_b)
    assert b_list.status_code == 200
    assert b_list.json()["total"] == 0


async def test_inventory_tools_write_permission_403(
    client: AsyncClient, make_auth: Any
) -> None:
    tenant_id = uuid4()
    read_auth = make_auth(tenant_id, ("supply:read",))

    imported = await client.post(
        "/api/v1/inventory-opening-imports",
        json={
            "import_key": "perm-001",
            "rows": [{"warehouse_name": "任意仓", "sku_code": "SKU-A", "qty": 1}],
        },
        headers=read_auth,
    )
    assert imported.status_code == 403
    assert imported.json()["code"] == "PERMISSION_DENIED"

    reconciled = await client.post(
        "/api/v1/inventory-reconciliations",
        json={
            "warehouse_id": str(uuid4()),
            "items": [{"sku_id": str(uuid4()), "platform_qty": 1}],
        },
        headers=read_auth,
    )
    assert reconciled.status_code == 403
    assert reconciled.json()["code"] == "PERMISSION_DENIED"

    # 读权限仍可访问预警与对账列表
    warnings = await client.get("/api/v1/inventory-warnings", headers=read_auth)
    assert warnings.status_code == 200
    reconciliations = await client.get("/api/v1/inventory-reconciliations", headers=read_auth)
    assert reconciliations.status_code == 200


async def test_opening_import_accepts_over_500_distinct_skus(
    client: AsyncClient, make_auth: Any, mock_sku_resolve: Any
) -> None:
    """期初导入 501 个 distinct SKU：分两次解析（每批 ≤500）整单成功。"""
    tenant_id = uuid4()
    auth = make_auth(tenant_id)
    await _make_warehouse(client, auth, "大批量期初仓")
    rows = [
        {"warehouse_name": "大批量期初仓", "sku_code": f"SKU-{i:04d}", "qty": 1}
        for i in range(501)
    ]

    resp = await client.post(
        "/api/v1/inventory-opening-imports",
        json={"import_key": "opening-501", "rows": rows},
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 501
    assert body["succeeded"] == 501
    assert body["failed"] == 0
    assert mock_sku_resolve.calls == 2
    assert mock_sku_resolve.batch_sizes == [500, 1]
