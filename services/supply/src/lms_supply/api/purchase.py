from __future__ import annotations

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, get_current_user, require_permission
from lms_shared.db import set_tenant
from lms_shared.errors import ConflictError, NotFoundError, PermissionDeniedError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_supply import service
from lms_supply.clients import ensure_sku_ids_exist
from lms_supply.errors import UnprocessableEntityError
from lms_supply.inventory import apply_on_hand_change
from lms_supply.models import (
    ApprovalRecord,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReturn,
    PurchaseReturnLine,
    Supplier,
    Warehouse,
)
from lms_supply.schemas import (
    ApprovalRecordResponse,
    PurchaseOrderCreate,
    PurchaseOrderDetailResponse,
    PurchaseOrderLineResponse,
    PurchaseOrderListResponse,
    PurchaseOrderReceiveLine,
    PurchaseOrderResponse,
    PurchaseOrderTransitionRequest,
    PurchaseReturnCreate,
    PurchaseReturnDetailResponse,
    PurchaseReturnLineResponse,
    PurchaseReturnListResponse,
    PurchaseReturnResponse,
    PurchaseReturnTransitionRequest,
)

router = APIRouter(prefix="/api/v1", tags=["purchase"])


async def _ensure_supplier_exists(
    session: AsyncSession, *, tenant_id: UUID, supplier_id: UUID
) -> None:
    exists = (
        await session.execute(
            select(Supplier.id).where(
                Supplier.tenant_id == tenant_id, Supplier.id == supplier_id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("供应商不存在")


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


async def _ensure_purchase_order_exists(
    session: AsyncSession, *, tenant_id: UUID, po_id: UUID
) -> None:
    exists = (
        await session.execute(
            select(PurchaseOrder.id).where(
                PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("采购单不存在")


def _ensure_status(label: str, status: str, allowed: set[str], action: str) -> None:
    if status not in allowed:
        raise ConflictError(f"{label}状态 {status} 不允许执行 {action}")


def _po_detail(
    po: PurchaseOrder, lines: list[PurchaseOrderLine]
) -> PurchaseOrderDetailResponse:
    base = PurchaseOrderResponse.model_validate(po)
    return PurchaseOrderDetailResponse(
        **base.model_dump(),
        lines=[PurchaseOrderLineResponse.model_validate(line) for line in lines],
    )


def _return_detail(
    ret: PurchaseReturn, lines: list[PurchaseReturnLine]
) -> PurchaseReturnDetailResponse:
    base = PurchaseReturnResponse.model_validate(ret)
    return PurchaseReturnDetailResponse(
        **base.model_dump(),
        lines=[PurchaseReturnLineResponse.model_validate(line) for line in lines],
    )


async def _load_po_lines(
    session: AsyncSession, *, tenant_id: UUID, po_id: UUID
) -> list[PurchaseOrderLine]:
    return list(
        (
            await session.execute(
                select(PurchaseOrderLine)
                .where(
                    PurchaseOrderLine.tenant_id == tenant_id,
                    PurchaseOrderLine.po_id == po_id,
                )
                .order_by(PurchaseOrderLine.created_at.asc(), PurchaseOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )


async def _load_return_lines(
    session: AsyncSession, *, tenant_id: UUID, return_id: UUID
) -> list[PurchaseReturnLine]:
    return list(
        (
            await session.execute(
                select(PurchaseReturnLine)
                .where(
                    PurchaseReturnLine.tenant_id == tenant_id,
                    PurchaseReturnLine.return_id == return_id,
                )
                .order_by(PurchaseReturnLine.created_at.asc(), PurchaseReturnLine.id.asc())
            )
        )
        .scalars()
        .all()
    )


@router.post("/purchase-orders", response_model=PurchaseOrderDetailResponse, status_code=201)
async def create_purchase_order(
    body: PurchaseOrderCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> PurchaseOrderDetailResponse:
    await set_tenant(session, current.tenant_id)
    # 幂等键命中直接返回原单（不重复校验与创建）
    if body.idempotency_key is not None:
        existing = (
            await session.execute(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == current.tenant_id,
                    PurchaseOrder.idempotency_key == body.idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing_lines = await _load_po_lines(
                session, tenant_id=current.tenant_id, po_id=existing.id
            )
            return _po_detail(existing, existing_lines)

    await _ensure_supplier_exists(
        session, tenant_id=current.tenant_id, supplier_id=body.supplier_id
    )
    await ensure_sku_ids_exist([line.sku_id for line in body.lines], tenant_id=current.tenant_id)
    total_amount = sum((Decimal(line.qty) * line.price for line in body.lines), Decimal("0"))
    po = PurchaseOrder(
        tenant_id=current.tenant_id,
        code=body.code,
        supplier_id=body.supplier_id,
        status="draft",
        total_amount=total_amount,
        currency=body.currency,
        expected_at=body.expected_at,
        remark=body.remark,
        idempotency_key=body.idempotency_key,
    )
    lines: list[PurchaseOrderLine] = []
    try:
        session.add(po)
        await session.flush()
        lines = [
            PurchaseOrderLine(
                tenant_id=current.tenant_id,
                po_id=po.id,
                sku_id=line.sku_id,
                qty=line.qty,
                price=line.price,
                received_qty=0,
            )
            for line in body.lines
        ]
        session.add_all(lines)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if body.idempotency_key is not None:
            # 并发同幂等键：回滚后重新登记租户上下文再查一次原单
            await set_tenant(session, current.tenant_id)
            existing = (
                await session.execute(
                    select(PurchaseOrder).where(
                        PurchaseOrder.tenant_id == current.tenant_id,
                        PurchaseOrder.idempotency_key == body.idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                existing_lines = await _load_po_lines(
                    session, tenant_id=current.tenant_id, po_id=existing.id
                )
                return _po_detail(existing, existing_lines)
        raise ConflictError("采购单编号已存在") from exc
    return _po_detail(po, lines)


@router.get("/purchase-orders", response_model=PurchaseOrderListResponse)
async def list_purchase_orders(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    status: Annotated[str | None, Query()] = None,
    supplier_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> PurchaseOrderListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [PurchaseOrder.tenant_id == current.tenant_id]
    if status is not None:
        conditions.append(PurchaseOrder.status == status)
    if supplier_id is not None:
        conditions.append(PurchaseOrder.supplier_id == supplier_id)
    total = (
        await session.execute(select(func.count()).select_from(PurchaseOrder).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(PurchaseOrder)
                .where(*conditions)
                .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return PurchaseOrderListResponse(
        items=[PurchaseOrderResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get("/purchase-orders/{po_id}", response_model=PurchaseOrderDetailResponse)
async def get_purchase_order(
    po_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> PurchaseOrderDetailResponse:
    await set_tenant(session, current.tenant_id)
    po = (
        await session.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.tenant_id == current.tenant_id, PurchaseOrder.id == po_id
            )
        )
    ).scalar_one_or_none()
    if po is None:
        raise NotFoundError("采购单不存在")
    lines = await _load_po_lines(session, tenant_id=current.tenant_id, po_id=po.id)
    return _po_detail(po, lines)


@router.get(
    "/purchase-orders/{po_id}/approvals", response_model=list[ApprovalRecordResponse]
)
async def list_purchase_order_approvals(
    po_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> list[ApprovalRecordResponse]:
    await set_tenant(session, current.tenant_id)
    await _ensure_purchase_order_exists(session, tenant_id=current.tenant_id, po_id=po_id)
    rows = list(
        (
            await session.execute(
                select(ApprovalRecord)
                .where(
                    ApprovalRecord.tenant_id == current.tenant_id,
                    ApprovalRecord.biz_type == "purchase_order",
                    ApprovalRecord.biz_id == po_id,
                )
                .order_by(ApprovalRecord.created_at.asc(), ApprovalRecord.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return [ApprovalRecordResponse.model_validate(row) for row in rows]


async def _receive_purchase_order(
    session: AsyncSession,
    *,
    po: PurchaseOrder,
    lines: list[PurchaseOrderLine],
    tenant_id: UUID,
    warehouse_id: UUID | None,
    requested: list[PurchaseOrderReceiveLine] | None,
) -> None:
    """按指定明细或全部未收齐明细收货，逐行写入库存并推进单据状态。"""
    if warehouse_id is None:
        raise UnprocessableEntityError("收货必须指定仓库")
    await _ensure_warehouse_exists(session, tenant_id=tenant_id, warehouse_id=warehouse_id)
    lines_by_id = {line.id: line for line in lines}
    targets: list[tuple[PurchaseOrderLine, int]] = []
    if requested is None:
        for line in lines:
            remaining = line.qty - line.received_qty
            if remaining > 0:
                targets.append((line, remaining))
    else:
        for item in requested:
            matched = lines_by_id.get(item.line_id)
            if matched is None:
                raise NotFoundError("采购单明细不存在")
            targets.append((matched, item.qty))
    # 先整体校验累计收货不超过采购数量，任一行超收整单冲突不落库
    planned: dict[UUID, int] = {}
    for line, qty in targets:
        total = planned.get(line.id, line.received_qty) + qty
        if total > line.qty:
            raise ConflictError("收货数量超过采购数量")
        planned[line.id] = total
    for line, qty in targets:
        await apply_on_hand_change(
            session,
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            sku_id=line.sku_id,
            delta=qty,
            change_type="inbound",
            ref_type="purchase_order",
            ref_id=po.id,
        )
        line.received_qty += qty
    if all(line.received_qty == line.qty for line in lines):
        po.status = "received"
    else:
        po.status = "partially_received"


@router.post(
    "/purchase-orders/{po_id}/transitions", response_model=PurchaseOrderDetailResponse
)
async def transition_purchase_order(
    po_id: UUID,
    body: PurchaseOrderTransitionRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(get_current_user)],
) -> PurchaseOrderDetailResponse:
    has_write = current.has_permission("supply:write")
    has_approve = current.has_permission("supply:approve")
    if not has_write and not has_approve:
        raise PermissionDeniedError("缺少权限: supply:write 或 supply:approve")
    if body.action in ("approve", "reject") and not has_approve:
        raise PermissionDeniedError("缺少权限: supply:approve")
    await set_tenant(session, current.tenant_id)
    # 事务级锁串行化同一采购单的并发流转，防止并发重复收货
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"po:{current.tenant_id}:{po_id}"},
    )
    po = (
        await session.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.tenant_id == current.tenant_id, PurchaseOrder.id == po_id
            )
        )
    ).scalar_one_or_none()
    if po is None:
        raise NotFoundError("采购单不存在")
    lines = await _load_po_lines(session, tenant_id=current.tenant_id, po_id=po.id)
    action = body.action
    if action == "submit":
        _ensure_status("采购单", po.status, {"draft"}, action)
        po.status = "pending_approval"
    elif action == "approve":
        _ensure_status("采购单", po.status, {"pending_approval"}, action)
        po.status = "approved"
        session.add(
            ApprovalRecord(
                tenant_id=current.tenant_id,
                biz_type="purchase_order",
                biz_id=po.id,
                node="pending_approval",
                approver_id=current.user_id,
                decision="approved",
                comment=body.comment,
            )
        )
    elif action == "reject":
        _ensure_status("采购单", po.status, {"pending_approval"}, action)
        po.status = "draft"
        session.add(
            ApprovalRecord(
                tenant_id=current.tenant_id,
                biz_type="purchase_order",
                biz_id=po.id,
                node="pending_approval",
                approver_id=current.user_id,
                decision="rejected",
                comment=body.comment,
            )
        )
    elif action == "order":
        _ensure_status("采购单", po.status, {"approved"}, action)
        po.status = "ordered"
    elif action == "receive":
        _ensure_status("采购单", po.status, {"ordered", "partially_received"}, action)
        await _receive_purchase_order(
            session,
            po=po,
            lines=lines,
            tenant_id=current.tenant_id,
            warehouse_id=body.warehouse_id,
            requested=body.lines,
        )
    elif action == "close":
        _ensure_status("采购单", po.status, {"received"}, action)
        po.status = "closed"
    else:
        _ensure_status("采购单", po.status, {"draft", "pending_approval", "approved"}, action)
        po.status = "cancelled"
    await session.commit()
    return _po_detail(po, lines)


@router.post("/purchase-returns", response_model=PurchaseReturnDetailResponse, status_code=201)
async def create_purchase_return(
    body: PurchaseReturnCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> PurchaseReturnDetailResponse:
    await set_tenant(session, current.tenant_id)
    await _ensure_purchase_order_exists(session, tenant_id=current.tenant_id, po_id=body.po_id)
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.warehouse_id
    )
    ret = PurchaseReturn(
        tenant_id=current.tenant_id,
        code=body.code,
        po_id=body.po_id,
        warehouse_id=body.warehouse_id,
        status="draft",
        reason=body.reason,
    )
    lines: list[PurchaseReturnLine] = []
    try:
        session.add(ret)
        await session.flush()
        lines = [
            PurchaseReturnLine(
                tenant_id=current.tenant_id,
                return_id=ret.id,
                sku_id=line.sku_id,
                qty=line.qty,
                price=line.price,
            )
            for line in body.lines
        ]
        session.add_all(lines)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("退货单编号已存在") from exc
    return _return_detail(ret, lines)


@router.get("/purchase-returns", response_model=PurchaseReturnListResponse)
async def list_purchase_returns(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    po_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> PurchaseReturnListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [PurchaseReturn.tenant_id == current.tenant_id]
    if po_id is not None:
        conditions.append(PurchaseReturn.po_id == po_id)
    total = (
        await session.execute(select(func.count()).select_from(PurchaseReturn).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(PurchaseReturn)
                .where(*conditions)
                .order_by(PurchaseReturn.created_at.desc(), PurchaseReturn.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return PurchaseReturnListResponse(
        items=[PurchaseReturnResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get("/purchase-returns/{return_id}", response_model=PurchaseReturnDetailResponse)
async def get_purchase_return(
    return_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> PurchaseReturnDetailResponse:
    await set_tenant(session, current.tenant_id)
    ret = (
        await session.execute(
            select(PurchaseReturn).where(
                PurchaseReturn.tenant_id == current.tenant_id, PurchaseReturn.id == return_id
            )
        )
    ).scalar_one_or_none()
    if ret is None:
        raise NotFoundError("退货单不存在")
    lines = await _load_return_lines(session, tenant_id=current.tenant_id, return_id=ret.id)
    return _return_detail(ret, lines)


@router.post(
    "/purchase-returns/{return_id}/transitions",
    response_model=PurchaseReturnDetailResponse,
)
async def transition_purchase_return(
    return_id: UUID,
    body: PurchaseReturnTransitionRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> PurchaseReturnDetailResponse:
    await set_tenant(session, current.tenant_id)
    # 事务级锁串行化同一退货单的并发流转，防重复扣减库存
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"pr:{current.tenant_id}:{return_id}"},
    )
    ret = (
        await session.execute(
            select(PurchaseReturn).where(
                PurchaseReturn.tenant_id == current.tenant_id, PurchaseReturn.id == return_id
            )
        )
    ).scalar_one_or_none()
    if ret is None:
        raise NotFoundError("退货单不存在")
    lines = await _load_return_lines(session, tenant_id=current.tenant_id, return_id=ret.id)
    _ensure_status("采购退货单", ret.status, {"draft"}, body.action)
    if body.action == "confirm":
        for line in lines:
            await apply_on_hand_change(
                session,
                tenant_id=current.tenant_id,
                warehouse_id=ret.warehouse_id,
                sku_id=line.sku_id,
                delta=-line.qty,
                change_type="purchase_return_out",
                ref_type="purchase_return",
                ref_id=ret.id,
            )
        ret.status = "completed"
    else:
        ret.status = "cancelled"
    await session.commit()
    return _return_detail(ret, lines)
