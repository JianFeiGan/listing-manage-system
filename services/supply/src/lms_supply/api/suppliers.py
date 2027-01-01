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
from lms_supply.models import SourcingOffer, Supplier
from lms_supply.schemas import (
    SourcingOfferCreate,
    SourcingOfferListResponse,
    SourcingOfferResponse,
    SourcingOfferUpdate,
    SupplierCreate,
    SupplierListResponse,
    SupplierResponse,
    SupplierStatus,
    SupplierUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["suppliers"])


@router.post("/suppliers", response_model=SupplierResponse, status_code=201)
async def create_supplier(
    body: SupplierCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> SupplierResponse:
    await set_tenant(session, current.tenant_id)
    supplier = Supplier(
        tenant_id=current.tenant_id,
        name=body.name,
        contact=body.contact,
        qualifications=body.qualifications,
        rating=body.rating,
        status=body.status,
    )
    session.add(supplier)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("供应商名称已存在") from exc
    return SupplierResponse.model_validate(supplier)


@router.get("/suppliers", response_model=SupplierListResponse)
async def list_suppliers(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    keyword: Annotated[str | None, Query()] = None,
    status: Annotated[SupplierStatus | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> SupplierListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [Supplier.tenant_id == current.tenant_id]
    if keyword:
        conditions.append(Supplier.name.ilike(f"%{keyword}%"))
    if status is not None:
        conditions.append(Supplier.status == status)
    total = (
        await session.execute(select(func.count()).select_from(Supplier).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(Supplier)
                .where(*conditions)
                .order_by(Supplier.created_at.desc(), Supplier.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return SupplierListResponse(
        items=[SupplierResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.get("/suppliers/{supplier_id}", response_model=SupplierResponse)
async def get_supplier(
    supplier_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
) -> SupplierResponse:
    await set_tenant(session, current.tenant_id)
    supplier = (
        await session.execute(
            select(Supplier).where(
                Supplier.tenant_id == current.tenant_id, Supplier.id == supplier_id
            )
        )
    ).scalar_one_or_none()
    if supplier is None:
        raise NotFoundError("供应商不存在")
    return SupplierResponse.model_validate(supplier)


@router.patch("/suppliers/{supplier_id}", response_model=SupplierResponse)
async def update_supplier(
    supplier_id: UUID,
    body: SupplierUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> SupplierResponse:
    await set_tenant(session, current.tenant_id)
    supplier = (
        await session.execute(
            select(Supplier).where(
                Supplier.tenant_id == current.tenant_id, Supplier.id == supplier_id
            )
        )
    ).scalar_one_or_none()
    if supplier is None:
        raise NotFoundError("供应商不存在")
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(supplier, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("供应商名称已存在") from exc
    return SupplierResponse.model_validate(supplier)


@router.post("/sourcing-offers", response_model=SourcingOfferResponse, status_code=201)
async def create_sourcing_offer(
    body: SourcingOfferCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> SourcingOfferResponse:
    await set_tenant(session, current.tenant_id)
    supplier_exists = (
        await session.execute(
            select(Supplier.id).where(
                Supplier.tenant_id == current.tenant_id, Supplier.id == body.supplier_id
            )
        )
    ).scalar_one_or_none()
    if supplier_exists is None:
        raise NotFoundError("供应商不存在")
    offer = SourcingOffer(
        tenant_id=current.tenant_id,
        supplier_id=body.supplier_id,
        sku_id=body.sku_id,
        price=body.price,
        currency=body.currency,
        moq=body.moq,
        lead_time_days=body.lead_time_days,
    )
    session.add(offer)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("该供应商该 SKU 的报价已存在") from exc
    return SourcingOfferResponse.model_validate(offer)


@router.get("/sourcing-offers", response_model=SourcingOfferListResponse)
async def list_sourcing_offers(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:read"))],
    supplier_id: Annotated[UUID | None, Query()] = None,
    sku_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> SourcingOfferListResponse:
    await set_tenant(session, current.tenant_id)
    conditions = [SourcingOffer.tenant_id == current.tenant_id]
    if supplier_id is not None:
        conditions.append(SourcingOffer.supplier_id == supplier_id)
    if sku_id is not None:
        conditions.append(SourcingOffer.sku_id == sku_id)
    total = (
        await session.execute(select(func.count()).select_from(SourcingOffer).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(SourcingOffer)
                .where(*conditions)
                .order_by(SourcingOffer.created_at.desc(), SourcingOffer.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return SourcingOfferListResponse(
        items=[SourcingOfferResponse.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.patch("/sourcing-offers/{offer_id}", response_model=SourcingOfferResponse)
async def update_sourcing_offer(
    offer_id: UUID,
    body: SourcingOfferUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("supply:write"))],
) -> SourcingOfferResponse:
    await set_tenant(session, current.tenant_id)
    offer = (
        await session.execute(
            select(SourcingOffer).where(
                SourcingOffer.tenant_id == current.tenant_id, SourcingOffer.id == offer_id
            )
        )
    ).scalar_one_or_none()
    if offer is None:
        raise NotFoundError("货源报价不存在")
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(offer, field, value)
    await session.commit()
    return SourcingOfferResponse.model_validate(offer)
