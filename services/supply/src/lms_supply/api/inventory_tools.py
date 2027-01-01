from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from lms_shared.errors import ConflictError, NotFoundError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_supply import service
from lms_supply.clients import ensure_sku_ids_exist, resolve_skus_batch
from lms_supply.errors import UnprocessableEntityError
from lms_supply.inventory import apply_on_hand_change
from lms_supply.models import (
    InventoryBalance,
    InventoryOpeningImport,
    InventoryReconciliation,
    InventoryReconciliationItem,
    Warehouse,
)
from lms_supply.schemas import (
    InventoryWarningResponse,
    OpeningImportFailure,
    OpeningImportRequest,
    OpeningImportResponse,
    ReconciliationCreate,
    ReconciliationDetailResponse,
    ReconciliationItemResponse,
    ReconciliationListResponse,
    ReconciliationResponse,
)

router = APIRouter(prefix="/api/v1", tags=["inventory-tools"])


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


def _opening_import_response(record: InventoryOpeningImport) -> OpeningImportResponse:
    return OpeningImportResponse(
        import_id=str(record.id),
        import_key=record.import_key,
        total=record.total,
        succeeded=record.succeeded,
        failed=record.failed,
        failures=[OpeningImportFailure.model_validate(item) for item in record.failures],
    )


def _reconciliation_detail(
    reconciliation: InventoryReconciliation, items: list[InventoryReconciliationItem]
) -> ReconciliationDetailResponse:
    base = ReconciliationResponse.model_validate(reconciliation)
    return ReconciliationDetailResponse(
        **base.model_dump(),
        items=[ReconciliationItemResponse.model_validate(item) for item in items],
    )


@router.post("/inventory-opening-imports", response_model=OpeningImportResponse)
async def create_opening_import(
    body: OpeningImportRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> OpeningImportResponse:
    await set_tenant(session, current.tenant_id)
    existing = (
        await session.execute(
            select(InventoryOpeningImport).where(
                InventoryOpeningImport.tenant_id == current.tenant_id,
                InventoryOpeningImport.import_key == body.import_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        # 幂等：直接返回首次记录，不调用 product、不重复加库存
        return _opening_import_response(existing)

    warehouses = (
        (
            await session.execute(
                select(Warehouse).where(Warehouse.tenant_id == current.tenant_id)
            )
        )
        .scalars()
        .all()
    )
    # 仅 active 仓可导入；同名时 active 优先，存在同名但全部停用视为不可用
    warehouse_map = {
        warehouse.name: warehouse.id
        for warehouse in warehouses
        if warehouse.status == "active"
    }
    codes = sorted({row.sku_code for row in body.rows if row.sku_code})
    found_map: dict[str, UUID] = {}
    if codes:
        found_map, _ = await resolve_skus_batch(codes, tenant_id=current.tenant_id)

    batch_id = uuid4()
    succeeded = 0
    failed = 0
    failures: list[OpeningImportFailure] = []
    for idx, row in enumerate(body.rows, start=1):
        reason: str | None = None
        if row.warehouse_name not in warehouse_map:
            reason = "仓库不存在或已停用"
        elif row.sku_code not in found_map:
            reason = "SKU 不存在"
        elif row.qty <= 0:
            reason = "数量必须大于 0"
        if reason is not None:
            failed += 1
            failures.append(
                OpeningImportFailure(
                    row=idx,
                    warehouse_name=row.warehouse_name,
                    sku_code=row.sku_code,
                    reason=reason,
                )
            )
            continue
        await apply_on_hand_change(
            session,
            tenant_id=current.tenant_id,
            warehouse_id=warehouse_map[row.warehouse_name],
            sku_id=found_map[row.sku_code],
            delta=row.qty,
            change_type="opening",
            ref_type="opening_import",
            ref_id=batch_id,
        )
        succeeded += 1

    record = InventoryOpeningImport(
        tenant_id=current.tenant_id,
        import_key=body.import_key,
        batch_id=batch_id,
        total=len(body.rows),
        succeeded=succeeded,
        failed=failed,
        failures=[failure.model_dump() for failure in failures],
    )
    try:
        session.add(record)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        # 并发同 import_key：回滚后重设租户上下文再查一次，命中则返回已存记录（幂等）
        await set_tenant(session, current.tenant_id)
        existing = (
            await session.execute(
                select(InventoryOpeningImport).where(
                    InventoryOpeningImport.tenant_id == current.tenant_id,
                    InventoryOpeningImport.import_key == body.import_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return _opening_import_response(existing)
        raise ConflictError("期初导入记录冲突") from exc
    return _opening_import_response(record)


@router.get("/inventory-warnings", response_model=list[InventoryWarningResponse])
async def list_inventory_warnings(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    warehouse_id: Annotated[UUID | None, Query()] = None,
    type: Annotated[Literal["safety_stock", "out_of_stock"] | None, Query()] = None,
) -> list[InventoryWarningResponse]:
    await set_tenant(session, current.tenant_id)
    if warehouse_id is not None:
        await _ensure_warehouse_exists(
            session, tenant_id=current.tenant_id, warehouse_id=warehouse_id
        )
    stmt = (
        select(InventoryBalance)
        .join(
            Warehouse,
            and_(
                Warehouse.tenant_id == InventoryBalance.tenant_id,
                Warehouse.id == InventoryBalance.warehouse_id,
            ),
        )
        .where(InventoryBalance.tenant_id == current.tenant_id)
    )
    if warehouse_id is not None:
        stmt = stmt.where(InventoryBalance.warehouse_id == warehouse_id)
    if type == "safety_stock":
        stmt = stmt.where(InventoryBalance.available < InventoryBalance.safety_stock)
    elif type == "out_of_stock":
        stmt = stmt.where(InventoryBalance.available == 0)
    else:
        stmt = stmt.where(
            or_(
                InventoryBalance.available < InventoryBalance.safety_stock,
                InventoryBalance.available == 0,
            )
        )
    stmt = stmt.order_by(InventoryBalance.warehouse_id.asc(), InventoryBalance.sku_id.asc())
    rows = (await session.execute(stmt)).scalars().all()
    return [
        InventoryWarningResponse(
            warehouse_id=row.warehouse_id,
            sku_id=row.sku_id,
            on_hand=row.on_hand,
            available=row.available,
            safety_stock=row.safety_stock,
            warning_type="out_of_stock" if row.available == 0 else "safety_stock",
        )
        for row in rows
    ]


@router.post("/inventory-reconciliations", response_model=ReconciliationDetailResponse)
async def create_reconciliation(
    body: ReconciliationCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> ReconciliationDetailResponse:
    await set_tenant(session, current.tenant_id)
    await _ensure_warehouse_exists(
        session, tenant_id=current.tenant_id, warehouse_id=body.warehouse_id
    )
    sku_ids = [item.sku_id for item in body.items]
    await ensure_sku_ids_exist(sku_ids, tenant_id=current.tenant_id)
    seen: set[UUID] = set()
    for sku_id in sku_ids:
        if sku_id in seen:
            raise UnprocessableEntityError("对账明细 SKU 重复")
        seen.add(sku_id)

    rows = (
        await session.execute(
            select(InventoryBalance.sku_id, InventoryBalance.on_hand).where(
                InventoryBalance.tenant_id == current.tenant_id,
                InventoryBalance.warehouse_id == body.warehouse_id,
                InventoryBalance.sku_id.in_(sku_ids),
            )
        )
    ).all()
    local_qty = {sku_id: on_hand for sku_id, on_hand in rows}

    reconciliation = InventoryReconciliation(
        tenant_id=current.tenant_id,
        warehouse_id=body.warehouse_id,
        source="platform",
        status="completed",
        total=len(body.items),
        mismatched=0,
    )
    session.add(reconciliation)
    await session.flush()

    items: list[InventoryReconciliationItem] = []
    mismatched = 0
    for item in body.items:
        local = local_qty.get(item.sku_id, 0)
        diff = item.platform_qty - local
        if diff != 0:
            mismatched += 1
        items.append(
            InventoryReconciliationItem(
                tenant_id=current.tenant_id,
                reconciliation_id=reconciliation.id,
                sku_id=item.sku_id,
                local_qty=local,
                platform_qty=item.platform_qty,
                diff_qty=diff,
                status="matched" if diff == 0 else "mismatched",
            )
        )
    reconciliation.mismatched = mismatched
    session.add_all(items)
    await session.commit()
    return _reconciliation_detail(reconciliation, items)


@router.get("/inventory-reconciliations", response_model=ReconciliationListResponse)
async def list_reconciliations(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    warehouse_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> ReconciliationListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [InventoryReconciliation.tenant_id == current.tenant_id]
    if warehouse_id is not None:
        conditions.append(InventoryReconciliation.warehouse_id == warehouse_id)
    total = (
        await session.execute(
            select(func.count())
            .select_from(InventoryReconciliation)
            .where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(InventoryReconciliation)
                .where(*conditions)
                .order_by(
                    InventoryReconciliation.created_at.desc(),
                    InventoryReconciliation.id.desc(),
                )
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return ReconciliationListResponse(
        items=[ReconciliationResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get(
    "/inventory-reconciliations/{reconciliation_id}",
    response_model=ReconciliationDetailResponse,
)
async def get_reconciliation(
    reconciliation_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> ReconciliationDetailResponse:
    await set_tenant(session, current.tenant_id)
    reconciliation = (
        await session.execute(
            select(InventoryReconciliation).where(
                InventoryReconciliation.tenant_id == current.tenant_id,
                InventoryReconciliation.id == reconciliation_id,
            )
        )
    ).scalar_one_or_none()
    if reconciliation is None:
        raise NotFoundError("对账记录不存在")
    items = list(
        (
            await session.execute(
                select(InventoryReconciliationItem)
                .where(
                    InventoryReconciliationItem.tenant_id == current.tenant_id,
                    InventoryReconciliationItem.reconciliation_id == reconciliation.id,
                )
                .order_by(
                    InventoryReconciliationItem.created_at.asc(),
                    InventoryReconciliationItem.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    return _reconciliation_detail(reconciliation, items)
