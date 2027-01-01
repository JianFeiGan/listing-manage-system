from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from lms_shared.errors import ConflictError, NotFoundError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_supply import service
from lms_supply.models import Warehouse
from lms_supply.schemas import (
    WarehouseCreate,
    WarehouseListResponse,
    WarehouseResponse,
    WarehouseUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["warehouses"])


@router.post("/warehouses", response_model=WarehouseResponse, status_code=201)
async def create_warehouse(
    body: WarehouseCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> WarehouseResponse:
    await set_tenant(session, current.tenant_id)
    warehouse = Warehouse(
        tenant_id=current.tenant_id,
        name=body.name,
        type=body.type,
        status=body.status,
    )
    session.add(warehouse)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("仓库名称已存在") from exc
    return WarehouseResponse.model_validate(warehouse)


@router.get("/warehouses", response_model=WarehouseListResponse)
async def list_warehouses(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> WarehouseListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [Warehouse.tenant_id == current.tenant_id]
    total = (
        await session.execute(select(func.count()).select_from(Warehouse).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(Warehouse)
                .where(*conditions)
                .order_by(Warehouse.created_at.desc(), Warehouse.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return WarehouseListResponse(
        items=[WarehouseResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.patch("/warehouses/{warehouse_id}", response_model=WarehouseResponse)
async def update_warehouse(
    warehouse_id: UUID,
    body: WarehouseUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> WarehouseResponse:
    await set_tenant(session, current.tenant_id)
    warehouse = (
        await session.execute(
            select(Warehouse).where(
                Warehouse.tenant_id == current.tenant_id, Warehouse.id == warehouse_id
            )
        )
    ).scalar_one_or_none()
    if warehouse is None:
        raise NotFoundError("仓库不存在")
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(warehouse, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("仓库名称已存在") from exc
    return WarehouseResponse.model_validate(warehouse)
