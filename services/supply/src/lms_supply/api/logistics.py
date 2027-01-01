from __future__ import annotations

from datetime import UTC, datetime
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
from lms_supply.models import LogisticsChannel, Shipment, ShipmentItem, TrackingEvent
from lms_supply.schemas import (
    LogisticsChannelCreate,
    LogisticsChannelListResponse,
    LogisticsChannelResponse,
    LogisticsChannelUpdate,
    ShipmentCreate,
    ShipmentDetailResponse,
    ShipmentItemResponse,
    ShipmentListResponse,
    ShipmentPackRequest,
    ShipmentResponse,
    ShipmentTransitionRequest,
    ShipmentUpdate,
    TrackingEventCreate,
    TrackingEventResponse,
)

router = APIRouter(prefix="/api/v1", tags=["logistics"])

# 终态：不允许改费用/轨迹或继续流转
TERMINAL_SHIPMENT_STATUSES = ("delivered", "cancelled")


def _shipment_detail(
    shipment: Shipment,
    items: list[ShipmentItem],
    tracking_events: list[TrackingEvent],
) -> ShipmentDetailResponse:
    base = ShipmentResponse.model_validate(shipment)
    return ShipmentDetailResponse(
        **base.model_dump(),
        items=[ShipmentItemResponse.model_validate(item) for item in items],
        tracking_events=[TrackingEventResponse.model_validate(event) for event in tracking_events],
    )


async def _lock_shipment(
    session: AsyncSession, *, tenant_id: UUID, shipment_id: UUID
) -> None:
    """对同一物流单的写操作加事务级 advisory lock，串行化 PATCH/pack/transitions/轨迹追加。"""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"shipment:{tenant_id}:{shipment_id}"},
    )


async def _load_shipment(
    session: AsyncSession, *, tenant_id: UUID, shipment_id: UUID
) -> Shipment:
    """按租户加载物流单；不存在或跨租户抛 404。"""
    shipment = (
        await session.execute(
            select(Shipment).where(Shipment.tenant_id == tenant_id, Shipment.id == shipment_id)
        )
    ).scalar_one_or_none()
    if shipment is None:
        raise NotFoundError("物流单不存在")
    return shipment


async def _load_shipment_items(
    session: AsyncSession, *, tenant_id: UUID, shipment_id: UUID
) -> list[ShipmentItem]:
    return list(
        (
            await session.execute(
                select(ShipmentItem)
                .where(
                    ShipmentItem.tenant_id == tenant_id,
                    ShipmentItem.shipment_id == shipment_id,
                )
                .order_by(ShipmentItem.created_at.asc(), ShipmentItem.id.asc())
            )
        )
        .scalars()
        .all()
    )


async def _load_tracking_events(
    session: AsyncSession, *, tenant_id: UUID, shipment_id: UUID
) -> list[TrackingEvent]:
    return list(
        (
            await session.execute(
                select(TrackingEvent)
                .where(
                    TrackingEvent.tenant_id == tenant_id,
                    TrackingEvent.shipment_id == shipment_id,
                )
                .order_by(
                    TrackingEvent.happened_at.asc(),
                    TrackingEvent.created_at.asc(),
                    TrackingEvent.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )


@router.post("/logistics-channels", response_model=LogisticsChannelResponse, status_code=201)
async def create_logistics_channel(
    body: LogisticsChannelCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> LogisticsChannelResponse:
    await set_tenant(session, current.tenant_id)
    channel = LogisticsChannel(
        tenant_id=current.tenant_id,
        name=body.name,
        carrier=body.carrier,
        type=body.type,
        status=body.status,
    )
    session.add(channel)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("物流渠道名称已存在") from exc
    return LogisticsChannelResponse.model_validate(channel)


@router.get("/logistics-channels", response_model=LogisticsChannelListResponse)
async def list_logistics_channels(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    type: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> LogisticsChannelListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [LogisticsChannel.tenant_id == current.tenant_id]
    if type is not None:
        conditions.append(LogisticsChannel.type == type)
    if status is not None:
        conditions.append(LogisticsChannel.status == status)
    total = (
        await session.execute(
            select(func.count()).select_from(LogisticsChannel).where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(LogisticsChannel)
                .where(*conditions)
                .order_by(LogisticsChannel.created_at.desc(), LogisticsChannel.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return LogisticsChannelListResponse(
        items=[LogisticsChannelResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.patch("/logistics-channels/{channel_id}", response_model=LogisticsChannelResponse)
async def update_logistics_channel(
    channel_id: UUID,
    body: LogisticsChannelUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> LogisticsChannelResponse:
    await set_tenant(session, current.tenant_id)
    channel = (
        await session.execute(
            select(LogisticsChannel).where(
                LogisticsChannel.tenant_id == current.tenant_id,
                LogisticsChannel.id == channel_id,
            )
        )
    ).scalar_one_or_none()
    if channel is None:
        raise NotFoundError("物流渠道不存在")
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(channel, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("物流渠道名称已存在") from exc
    return LogisticsChannelResponse.model_validate(channel)


@router.post("/shipments", response_model=ShipmentDetailResponse, status_code=201)
async def create_shipment(
    body: ShipmentCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> ShipmentDetailResponse:
    await set_tenant(session, current.tenant_id)
    channel = (
        await session.execute(
            select(LogisticsChannel).where(
                LogisticsChannel.tenant_id == current.tenant_id,
                LogisticsChannel.id == body.channel_id,
            )
        )
    ).scalar_one_or_none()
    if channel is None:
        raise NotFoundError("物流渠道不存在")
    if channel.status != "active":
        raise ConflictError("物流渠道已停用")
    existing = (
        await session.execute(
            select(Shipment.id).where(
                Shipment.tenant_id == current.tenant_id,
                Shipment.shipment_no == body.shipment_no,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("物流单号已存在")
    await ensure_sku_ids_exist([item.sku_id for item in body.items], tenant_id=current.tenant_id)

    shipment = Shipment(
        tenant_id=current.tenant_id,
        shipment_no=body.shipment_no,
        channel_id=body.channel_id,
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        tracking_no=body.tracking_no,
        status="planned",
        cost=body.cost,
        currency=body.currency,
    )
    items: list[ShipmentItem] = []
    event: TrackingEvent | None = None
    try:
        session.add(shipment)
        await session.flush()
        items = [
            ShipmentItem(
                tenant_id=current.tenant_id,
                shipment_id=shipment.id,
                sku_id=item.sku_id,
                planned_qty=item.planned_qty,
                packed_qty=0,
            )
            for item in body.items
        ]
        session.add_all(items)
        event = TrackingEvent(
            tenant_id=current.tenant_id,
            shipment_id=shipment.id,
            happened_at=datetime.now(UTC),
            description="创建物流单",
        )
        session.add(event)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("物流单号已存在") from exc
    assert event is not None
    return _shipment_detail(shipment, items, [event])


@router.get("/shipments", response_model=ShipmentListResponse)
async def list_shipments(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    status: Annotated[str | None, Query()] = None,
    channel_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> ShipmentListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [Shipment.tenant_id == current.tenant_id]
    if status is not None:
        conditions.append(Shipment.status == status)
    if channel_id is not None:
        conditions.append(Shipment.channel_id == channel_id)
    total = (
        await session.execute(select(func.count()).select_from(Shipment).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(Shipment)
                .where(*conditions)
                .order_by(Shipment.created_at.desc(), Shipment.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return ShipmentListResponse(
        items=[ShipmentResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get("/shipments/{shipment_id}", response_model=ShipmentDetailResponse)
async def get_shipment(
    shipment_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> ShipmentDetailResponse:
    await set_tenant(session, current.tenant_id)
    shipment = await _load_shipment(
        session, tenant_id=current.tenant_id, shipment_id=shipment_id
    )
    items = await _load_shipment_items(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    events = await _load_tracking_events(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    return _shipment_detail(shipment, items, events)


@router.patch("/shipments/{shipment_id}", response_model=ShipmentDetailResponse)
async def update_shipment(
    shipment_id: UUID,
    body: ShipmentUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> ShipmentDetailResponse:
    await set_tenant(session, current.tenant_id)
    await _lock_shipment(session, tenant_id=current.tenant_id, shipment_id=shipment_id)
    shipment = await _load_shipment(
        session, tenant_id=current.tenant_id, shipment_id=shipment_id
    )
    if shipment.status in TERMINAL_SHIPMENT_STATUSES:
        raise ConflictError(f"物流单状态 {shipment.status} 不允许修改")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(shipment, field, value)
    await session.flush()
    # commit 会结束当前事务并丢失 set_config(..., true) 的租户上下文，故详情在 commit 前加载
    items = await _load_shipment_items(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    events = await _load_tracking_events(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    await session.commit()
    return _shipment_detail(shipment, items, events)


@router.post("/shipments/{shipment_id}/pack", response_model=ShipmentDetailResponse)
async def pack_shipment(
    shipment_id: UUID,
    body: ShipmentPackRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> ShipmentDetailResponse:
    await set_tenant(session, current.tenant_id)
    await _lock_shipment(session, tenant_id=current.tenant_id, shipment_id=shipment_id)
    shipment = await _load_shipment(
        session, tenant_id=current.tenant_id, shipment_id=shipment_id
    )
    if shipment.status not in ("planned", "packing"):
        raise ConflictError(f"物流单状态 {shipment.status} 不允许装箱")
    seen: set[UUID] = set()
    for entry in body.items:
        if entry.item_id in seen:
            raise UnprocessableEntityError("装箱明细重复")
        seen.add(entry.item_id)
    items = await _load_shipment_items(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    by_id = {item.id: item for item in items}
    updates: list[tuple[ShipmentItem, int, str | None]] = []
    for entry in body.items:
        item = by_id.get(entry.item_id)
        if item is None:
            raise NotFoundError("发货明细不存在")
        if entry.packed_qty > item.planned_qty:
            raise UnprocessableEntityError("装箱数量不能超过计划数量")
        updates.append((item, entry.packed_qty, entry.carton_no))
    # 全部校验通过后再落库，避免部分更新
    for item, packed_qty, carton_no in updates:
        item.packed_qty = packed_qty
        item.carton_no = carton_no
    shipment.status = "packing"
    await session.flush()
    events = await _load_tracking_events(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    await session.commit()
    return _shipment_detail(shipment, items, events)


@router.post("/shipments/{shipment_id}/transitions", response_model=ShipmentDetailResponse)
async def transition_shipment(
    shipment_id: UUID,
    body: ShipmentTransitionRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> ShipmentDetailResponse:
    await set_tenant(session, current.tenant_id)
    await _lock_shipment(session, tenant_id=current.tenant_id, shipment_id=shipment_id)
    shipment = await _load_shipment(
        session, tenant_id=current.tenant_id, shipment_id=shipment_id
    )
    items = await _load_shipment_items(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    if body.action == "ship":
        if shipment.status not in ("planned", "packing"):
            raise ConflictError(f"物流单状态 {shipment.status} 不允许执行 ship")
        if not any(item.packed_qty > 0 for item in items):
            raise ConflictError("尚未装箱")
        new_status = "shipped"
    elif body.action == "start_transit":
        if shipment.status != "shipped":
            raise ConflictError(f"物流单状态 {shipment.status} 不允许执行 start_transit")
        new_status = "in_transit"
    elif body.action == "deliver":
        if shipment.status != "in_transit":
            raise ConflictError(f"物流单状态 {shipment.status} 不允许执行 deliver")
        new_status = "delivered"
    else:
        if shipment.status not in ("planned", "packing", "shipped"):
            raise ConflictError(f"物流单状态 {shipment.status} 不允许执行 cancel")
        new_status = "cancelled"
    shipment.status = new_status
    session.add(
        TrackingEvent(
            tenant_id=current.tenant_id,
            shipment_id=shipment.id,
            happened_at=datetime.now(UTC),
            description=body.description or f"物流状态变更为 {new_status}",
        )
    )
    await session.flush()
    events = await _load_tracking_events(
        session, tenant_id=current.tenant_id, shipment_id=shipment.id
    )
    await session.commit()
    return _shipment_detail(shipment, items, events)


@router.post(
    "/shipments/{shipment_id}/tracking-events",
    response_model=TrackingEventResponse,
    status_code=201,
)
async def create_tracking_event(
    shipment_id: UUID,
    body: TrackingEventCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> TrackingEventResponse:
    await set_tenant(session, current.tenant_id)
    await _lock_shipment(session, tenant_id=current.tenant_id, shipment_id=shipment_id)
    shipment = await _load_shipment(
        session, tenant_id=current.tenant_id, shipment_id=shipment_id
    )
    if shipment.status in TERMINAL_SHIPMENT_STATUSES:
        raise ConflictError(f"物流单状态 {shipment.status} 不允许追加轨迹")
    event = TrackingEvent(
        tenant_id=current.tenant_id,
        shipment_id=shipment.id,
        happened_at=body.happened_at or datetime.now(UTC),
        description=body.description,
        location=body.location,
    )
    session.add(event)
    await session.commit()
    return TrackingEventResponse.model_validate(event)
