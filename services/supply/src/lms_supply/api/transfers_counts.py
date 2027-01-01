from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from lms_shared.errors import ConflictError, NotFoundError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_supply import service
from lms_supply.clients import ensure_sku_ids_exist
from lms_supply.errors import UnprocessableEntityError
from lms_supply.inventory import add_in_transit, apply_on_hand_change
from lms_supply.models import (
    InventoryBalance,
    StockCount,
    StockCountLine,
    StockTransfer,
    StockTransferLine,
    Warehouse,
)
from lms_supply.schemas import (
    StockCountCreate,
    StockCountDetailResponse,
    StockCountLineResponse,
    StockCountLinesUpdate,
    StockCountListResponse,
    StockCountResponse,
    StockCountTransitionRequest,
    StockTransferCreate,
    StockTransferDetailResponse,
    StockTransferLineResponse,
    StockTransferListResponse,
    StockTransferResponse,
    StockTransferTransitionRequest,
)

router = APIRouter(prefix="/api/v1", tags=["inventory-operations"])


async def _ensure_warehouse_exists(
    session: AsyncSession, *, tenant_id: UUID, warehouse_id: UUID
) -> None:
    exists = (
        await session.execute(
            select(Warehouse.id).where(
                Warehouse.tenant_id == tenant_id, Warehouse.id == warehouse_id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("仓库不存在")


def _ensure_status(label: str, status: str, allowed: set[str], action: str) -> None:
    if status not in allowed:
        raise ConflictError(f"{label}状态 {status} 不允许执行 {action}")


def _transfer_detail(
    transfer: StockTransfer, lines: list[StockTransferLine]
) -> StockTransferDetailResponse:
    base = StockTransferResponse.model_validate(transfer)
    return StockTransferDetailResponse(
        **base.model_dump(),
        lines=[StockTransferLineResponse.model_validate(line) for line in lines],
    )


def _count_detail(count: StockCount, lines: list[StockCountLine]) -> StockCountDetailResponse:
    base = StockCountResponse.model_validate(count)
    return StockCountDetailResponse(
        **base.model_dump(),
        lines=[StockCountLineResponse.model_validate(line) for line in lines],
    )


async def _load_transfer_lines(
    session: AsyncSession, *, tenant_id: UUID, transfer_id: UUID
) -> list[StockTransferLine]:
    return list(
        (
            await session.execute(
                select(StockTransferLine)
                .where(
                    StockTransferLine.tenant_id == tenant_id,
                    StockTransferLine.transfer_id == transfer_id,
                )
                .order_by(StockTransferLine.created_at.asc(), StockTransferLine.id.asc())
            )
        )
        .scalars()
        .all()
    )


async def _load_count_lines(
    session: AsyncSession, *, tenant_id: UUID, count_id: UUID
) -> list[StockCountLine]:
    return list(
        (
            await session.execute(
                select(StockCountLine)
                .where(
                    StockCountLine.tenant_id == tenant_id,
                    StockCountLine.count_id == count_id,
                )
                .order_by(StockCountLine.created_at.asc(), StockCountLine.id.asc())
            )
        )
        .scalars()
        .all()
    )


@router.post("/stock-transfers", response_model=StockTransferDetailResponse, status_code=201)
async def create_stock_transfer(
    body: StockTransferCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> StockTransferDetailResponse:
    await set_tenant(session, current.tenant_id)
    if body.from_warehouse_id == body.to_warehouse_id:
        raise UnprocessableEntityError("调出仓与调入仓不能相同")
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.from_warehouse_id
    )
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.to_warehouse_id
    )
    await ensure_sku_ids_exist([line.sku_id for line in body.lines], tenant_id=current.tenant_id)
    transfer = StockTransfer(
        tenant_id=current.tenant_id,
        code=body.code,
        from_warehouse_id=body.from_warehouse_id,
        to_warehouse_id=body.to_warehouse_id,
        status="draft",
    )
    lines: list[StockTransferLine] = []
    try:
        session.add(transfer)
        await session.flush()
        lines = [
            StockTransferLine(
                tenant_id=current.tenant_id,
                transfer_id=transfer.id,
                sku_id=line.sku_id,
                qty=line.qty,
            )
            for line in body.lines
        ]
        session.add_all(lines)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("调拨单编号已存在") from exc
    return _transfer_detail(transfer, lines)


@router.get("/stock-transfers", response_model=StockTransferListResponse)
async def list_stock_transfers(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    status: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> StockTransferListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [StockTransfer.tenant_id == current.tenant_id]
    if status is not None:
        conditions.append(StockTransfer.status == status)
    total = (
        await session.execute(select(func.count()).select_from(StockTransfer).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(StockTransfer)
                .where(*conditions)
                .order_by(StockTransfer.created_at.desc(), StockTransfer.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return StockTransferListResponse(
        items=[StockTransferResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get("/stock-transfers/{transfer_id}", response_model=StockTransferDetailResponse)
async def get_stock_transfer(
    transfer_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> StockTransferDetailResponse:
    await set_tenant(session, current.tenant_id)
    transfer = (
        await session.execute(
            select(StockTransfer).where(
                StockTransfer.tenant_id == current.tenant_id, StockTransfer.id == transfer_id
            )
        )
    ).scalar_one_or_none()
    if transfer is None:
        raise NotFoundError("调拨单不存在")
    lines = await _load_transfer_lines(
        session, tenant_id=current.tenant_id, transfer_id=transfer.id
    )
    return _transfer_detail(transfer, lines)


@router.post(
    "/stock-transfers/{transfer_id}/transitions",
    response_model=StockTransferDetailResponse,
)
async def transition_stock_transfer(
    transfer_id: UUID,
    body: StockTransferTransitionRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> StockTransferDetailResponse:
    await set_tenant(session, current.tenant_id)
    # 事务级锁串行化同一调拨单的并发流转，防重复发货/收货
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"st:{current.tenant_id}:{transfer_id}"},
    )
    transfer = (
        await session.execute(
            select(StockTransfer).where(
                StockTransfer.tenant_id == current.tenant_id, StockTransfer.id == transfer_id
            )
        )
    ).scalar_one_or_none()
    if transfer is None:
        raise NotFoundError("调拨单不存在")
    lines = await _load_transfer_lines(
        session, tenant_id=current.tenant_id, transfer_id=transfer.id
    )
    if body.action == "ship":
        _ensure_status("调拨单", transfer.status, {"draft"}, body.action)
        for line in lines:
            await apply_on_hand_change(
                session,
                tenant_id=current.tenant_id,
                warehouse_id=transfer.from_warehouse_id,
                sku_id=line.sku_id,
                delta=-line.qty,
                change_type="transfer_out",
                ref_type="stock_transfer",
                ref_id=transfer.id,
            )
            await add_in_transit(
                session,
                tenant_id=current.tenant_id,
                warehouse_id=transfer.to_warehouse_id,
                sku_id=line.sku_id,
                delta=line.qty,
            )
        transfer.status = "in_transit"
    elif body.action == "receive":
        _ensure_status("调拨单", transfer.status, {"in_transit"}, body.action)
        for line in lines:
            await add_in_transit(
                session,
                tenant_id=current.tenant_id,
                warehouse_id=transfer.to_warehouse_id,
                sku_id=line.sku_id,
                delta=-line.qty,
            )
            await session.flush()
            await apply_on_hand_change(
                session,
                tenant_id=current.tenant_id,
                warehouse_id=transfer.to_warehouse_id,
                sku_id=line.sku_id,
                delta=line.qty,
                change_type="transfer_in",
                ref_type="stock_transfer",
                ref_id=transfer.id,
            )
        transfer.status = "received"
    else:
        _ensure_status("调拨单", transfer.status, {"draft"}, body.action)
        transfer.status = "cancelled"
    await session.commit()
    return _transfer_detail(transfer, lines)


@router.post("/stock-counts", response_model=StockCountDetailResponse, status_code=201)
async def create_stock_count(
    body: StockCountCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> StockCountDetailResponse:
    await set_tenant(session, current.tenant_id)
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.warehouse_id
    )
    count = StockCount(
        tenant_id=current.tenant_id,
        code=body.code,
        warehouse_id=body.warehouse_id,
        status="draft",
    )
    try:
        session.add(count)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("盘点单编号已存在") from exc
    return _count_detail(count, [])


@router.get("/stock-counts", response_model=StockCountListResponse)
async def list_stock_counts(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    status: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> StockCountListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [StockCount.tenant_id == current.tenant_id]
    if status is not None:
        conditions.append(StockCount.status == status)
    total = (
        await session.execute(select(func.count()).select_from(StockCount).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(StockCount)
                .where(*conditions)
                .order_by(StockCount.created_at.desc(), StockCount.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return StockCountListResponse(
        items=[StockCountResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get("/stock-counts/{count_id}", response_model=StockCountDetailResponse)
async def get_stock_count(
    count_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> StockCountDetailResponse:
    await set_tenant(session, current.tenant_id)
    count = (
        await session.execute(
            select(StockCount).where(
                StockCount.tenant_id == current.tenant_id, StockCount.id == count_id
            )
        )
    ).scalar_one_or_none()
    if count is None:
        raise NotFoundError("盘点单不存在")
    lines = await _load_count_lines(session, tenant_id=current.tenant_id, count_id=count.id)
    return _count_detail(count, lines)


@router.put("/stock-counts/{count_id}/lines", response_model=StockCountDetailResponse)
async def upsert_stock_count_lines(
    count_id: UUID,
    body: StockCountLinesUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> StockCountDetailResponse:
    await set_tenant(session, current.tenant_id)
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"sc:{current.tenant_id}:{count_id}"},
    )
    count = (
        await session.execute(
            select(StockCount).where(
                StockCount.tenant_id == current.tenant_id, StockCount.id == count_id
            )
        )
    ).scalar_one_or_none()
    if count is None:
        raise NotFoundError("盘点单不存在")
    if count.status != "counting":
        raise ConflictError(f"盘点单状态 {count.status} 不允许修改明细")
    await ensure_sku_ids_exist([line.sku_id for line in body.lines], tenant_id=current.tenant_id)
    seen: set[UUID] = set()
    for item in body.lines:
        if item.sku_id in seen:
            raise UnprocessableEntityError("盘点明细 SKU 重复")
        seen.add(item.sku_id)
    lines = await _load_count_lines(session, tenant_id=current.tenant_id, count_id=count.id)
    by_sku = {line.sku_id: line for line in lines}
    new_skus = [item.sku_id for item in body.lines if item.sku_id not in by_sku]
    balances: dict[UUID, int] = {}
    if new_skus:
        rows = (
            await session.execute(
                select(InventoryBalance.sku_id, InventoryBalance.on_hand).where(
                    InventoryBalance.tenant_id == current.tenant_id,
                    InventoryBalance.warehouse_id == count.warehouse_id,
                    InventoryBalance.sku_id.in_(new_skus),
                )
            )
        ).all()
        balances = {sku_id: on_hand for sku_id, on_hand in rows}
    for item in body.lines:
        existing = by_sku.get(item.sku_id)
        if existing is not None:
            existing.counted_qty = item.counted_qty
        else:
            session.add(
                StockCountLine(
                    tenant_id=current.tenant_id,
                    count_id=count.id,
                    sku_id=item.sku_id,
                    book_qty=balances.get(item.sku_id, 0),
                    counted_qty=item.counted_qty,
                )
            )
    await session.flush()
    lines = await _load_count_lines(session, tenant_id=current.tenant_id, count_id=count.id)
    await session.commit()
    return _count_detail(count, lines)


@router.post(
    "/stock-counts/{count_id}/transitions", response_model=StockCountDetailResponse
)
async def transition_stock_count(
    count_id: UUID,
    body: StockCountTransitionRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> StockCountDetailResponse:
    await set_tenant(session, current.tenant_id)
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"sc:{current.tenant_id}:{count_id}"},
    )
    count = (
        await session.execute(
            select(StockCount).where(
                StockCount.tenant_id == current.tenant_id, StockCount.id == count_id
            )
        )
    ).scalar_one_or_none()
    if count is None:
        raise NotFoundError("盘点单不存在")
    lines = await _load_count_lines(session, tenant_id=current.tenant_id, count_id=count.id)
    if body.action == "start":
        _ensure_status("盘点单", count.status, {"draft"}, body.action)
        if not lines:
            # 快照该仓当前全部库存余额行，counted_qty 留空待录入
            balances = list(
                (
                    await session.execute(
                        select(InventoryBalance)
                        .where(
                            InventoryBalance.tenant_id == current.tenant_id,
                            InventoryBalance.warehouse_id == count.warehouse_id,
                        )
                        .order_by(InventoryBalance.sku_id.asc())
                    )
                )
                .scalars()
                .all()
            )
            lines = [
                StockCountLine(
                    tenant_id=current.tenant_id,
                    count_id=count.id,
                    sku_id=balance.sku_id,
                    book_qty=balance.on_hand,
                    counted_qty=None,
                )
                for balance in balances
            ]
            session.add_all(lines)
            await session.flush()
        count.status = "counting"
    elif body.action == "complete":
        _ensure_status("盘点单", count.status, {"counting"}, body.action)
        for line in lines:
            if line.counted_qty is None:
                continue
            balance = (
                await session.execute(
                    select(InventoryBalance).where(
                        InventoryBalance.tenant_id == current.tenant_id,
                        InventoryBalance.warehouse_id == count.warehouse_id,
                        InventoryBalance.sku_id == line.sku_id,
                    )
                )
            ).scalar_one_or_none()
            current_on_hand = balance.on_hand if balance is not None else 0
            diff = line.counted_qty - current_on_hand
            if diff != 0:
                await apply_on_hand_change(
                    session,
                    tenant_id=current.tenant_id,
                    warehouse_id=count.warehouse_id,
                    sku_id=line.sku_id,
                    delta=diff,
                    change_type="count_adjust",
                    ref_type="stock_count",
                    ref_id=count.id,
                )
        count.status = "completed"
    else:
        _ensure_status("盘点单", count.status, {"draft", "counting"}, body.action)
        count.status = "cancelled"
    await session.commit()
    return _count_detail(count, lines)
