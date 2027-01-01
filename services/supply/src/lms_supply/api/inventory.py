from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from lms_shared.errors import NotFoundError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lms_supply import service
from lms_supply.inventory import apply_on_hand_change
from lms_supply.models import InventoryBalance, InventoryLedger, Warehouse
from lms_supply.schemas import (
    InventoryAdjustmentCreate,
    InventoryBalanceListResponse,
    InventoryBalanceResponse,
    InventoryLedgerListResponse,
    InventoryLedgerResponse,
    SafetyStockUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["inventory"])


async def _ensure_warehouse_exists(
    session: AsyncSession, *, tenant_id: UUID, warehouse_id: UUID
) -> None:
    """仓库不存在（含跨租户）时抛 404。"""
    exists = (
        await session.execute(
            select(Warehouse.id).where(
                Warehouse.tenant_id == tenant_id, Warehouse.id == warehouse_id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("仓库不存在")


@router.put("/inventory-balances/safety-stock", response_model=InventoryBalanceResponse)
async def set_safety_stock(
    body: SafetyStockUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> InventoryBalanceResponse:
    await set_tenant(session, current.tenant_id)
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.warehouse_id
    )
    # 与库存变动共用同一把事务级锁，避免并发建行触发唯一约束冲突
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"{current.tenant_id}:{body.warehouse_id}:{body.sku_id}"},
    )
    balance = (
        await session.execute(
            select(InventoryBalance)
            .where(
                InventoryBalance.tenant_id == current.tenant_id,
                InventoryBalance.warehouse_id == body.warehouse_id,
                InventoryBalance.sku_id == body.sku_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if balance is None:
        balance = InventoryBalance(
            tenant_id=current.tenant_id,
            warehouse_id=body.warehouse_id,
            sku_id=body.sku_id,
            safety_stock=body.safety_stock,
        )
        session.add(balance)
    else:
        balance.safety_stock = body.safety_stock
    await session.commit()
    return InventoryBalanceResponse.model_validate(balance)


@router.get("/inventory-balances", response_model=InventoryBalanceListResponse)
async def list_inventory_balances(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    warehouse_id: Annotated[UUID | None, Query()] = None,
    sku_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> InventoryBalanceListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [InventoryBalance.tenant_id == current.tenant_id]
    if warehouse_id is not None:
        conditions.append(InventoryBalance.warehouse_id == warehouse_id)
    if sku_id is not None:
        conditions.append(InventoryBalance.sku_id == sku_id)
    total = (
        await session.execute(
            select(func.count()).select_from(InventoryBalance).where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(InventoryBalance)
                .where(*conditions)
                .order_by(InventoryBalance.created_at.desc(), InventoryBalance.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return InventoryBalanceListResponse(
        items=[InventoryBalanceResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.post("/inventory-adjustments", response_model=InventoryBalanceResponse)
async def create_inventory_adjustment(
    body: InventoryAdjustmentCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> InventoryBalanceResponse:
    await set_tenant(session, current.tenant_id)
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.warehouse_id
    )
    delta = -body.qty if body.change_type == "outbound" else body.qty
    balance = await apply_on_hand_change(
        session,
        tenant_id=current.tenant_id,
        warehouse_id=body.warehouse_id,
        sku_id=body.sku_id,
        delta=delta,
        change_type=body.change_type,
        ref_type="manual_adjustment",
        ref_id=uuid4(),
    )
    await session.commit()
    return InventoryBalanceResponse.model_validate(balance)


@router.get("/inventory-ledger", response_model=InventoryLedgerListResponse)
async def list_inventory_ledger(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    warehouse_id: Annotated[UUID | None, Query()] = None,
    sku_id: Annotated[UUID | None, Query()] = None,
    change_type: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> InventoryLedgerListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [InventoryLedger.tenant_id == current.tenant_id]
    if warehouse_id is not None:
        conditions.append(InventoryLedger.warehouse_id == warehouse_id)
    if sku_id is not None:
        conditions.append(InventoryLedger.sku_id == sku_id)
    if change_type is not None:
        conditions.append(InventoryLedger.change_type == change_type)
    total = (
        await session.execute(
            select(func.count()).select_from(InventoryLedger).where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(InventoryLedger)
                .where(*conditions)
                .order_by(InventoryLedger.occurred_at.desc(), InventoryLedger.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return InventoryLedgerListResponse(
        items=[InventoryLedgerResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )
