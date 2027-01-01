from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from lms_shared.errors import ConflictError
from lms_shared.events import make_event
from lms_shared.outbox import add_event
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lms_supply.models import InventoryBalance, InventoryLedger


async def apply_on_hand_change(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_id: UUID,
    sku_id: UUID,
    delta: int,
    change_type: str,
    ref_type: str,
    ref_id: UUID,
) -> InventoryBalance:
    """调整库存 on_hand/available 并写流水与 outbox（不 commit，由外层统一提交）。

    同租户同仓同 SKU 通过事务级 advisory lock 串行化；delta 非零且结果不得为负，
    库存不足抛 ConflictError 由外层回滚（不写流水）。
    """
    if delta == 0:
        raise ValueError("delta 不能为 0")
    # 串行化同一 (tenant, warehouse, sku) 的库存变更，避免并发超扣与并发建行冲突
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"{tenant_id}:{warehouse_id}:{sku_id}"},
    )
    balance = (
        await session.execute(
            select(InventoryBalance)
            .where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.warehouse_id == warehouse_id,
                InventoryBalance.sku_id == sku_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if balance is None:
        balance = InventoryBalance(
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            on_hand=0,
            available=0,
        )
        session.add(balance)
        await session.flush()

    if balance.on_hand + delta < 0 or balance.available + delta < 0:
        raise ConflictError("库存不足")

    old_on_hand = balance.on_hand
    balance.on_hand = balance.on_hand + delta
    balance.available = balance.available + delta
    balance.version += 1
    await session.flush()

    session.add(
        InventoryLedger(
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            change_type=change_type,
            qty_delta=delta,
            before_qty=old_on_hand,
            after_qty=balance.on_hand,
            ref_type=ref_type,
            ref_id=ref_id,
            occurred_at=datetime.now(UTC),
        )
    )
    await session.flush()
    await add_event(
        session,
        make_event(
            event_type="inventory.balance.changed",
            tenant_id=tenant_id,
            aggregate_type="InventoryBalance",
            aggregate_id=balance.id,
            payload={
                "sku_id": str(sku_id),
                "warehouse_id": str(warehouse_id),
                "delta": delta,
                "on_hand": balance.on_hand,
                "available": balance.available,
            },
        ),
    )
    return balance


async def add_in_transit(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_id: UUID,
    sku_id: UUID,
    delta: int,
) -> InventoryBalance:
    """调整在途库存 in_transit（不 commit，由外层统一提交）。

    与 apply_on_hand_change 共用同一把 (tenant, warehouse, sku) 事务级 advisory lock；
    只改 in_transit 与 version，不改 on_hand/available，不写 inventory_ledger、不写 outbox。
    结果不得为负，否则抛 ConflictError("在途库存不足")。
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"{tenant_id}:{warehouse_id}:{sku_id}"},
    )
    balance = (
        await session.execute(
            select(InventoryBalance)
            .where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.warehouse_id == warehouse_id,
                InventoryBalance.sku_id == sku_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if balance is None:
        balance = InventoryBalance(
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            on_hand=0,
            available=0,
            in_transit=0,
        )
        session.add(balance)
        await session.flush()
    if balance.in_transit + delta < 0:
        raise ConflictError("在途库存不足")
    balance.in_transit = balance.in_transit + delta
    balance.version += 1
    await session.flush()
    return balance
