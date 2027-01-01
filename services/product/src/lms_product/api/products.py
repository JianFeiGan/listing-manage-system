from __future__ import annotations

import csv
import io
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_product import service
from lms_product.schemas import (
    ChannelMappingCreate,
    ChannelMappingResponse,
    ChannelMappingUpdate,
    ProductImageCreate,
    ProductImageResponse,
    SkuCreate,
    SkuResponse,
    SkuUpdate,
    SpuCreate,
    SpuImportFailure,
    SpuImportRequest,
    SpuImportResponse,
    SpuListResponse,
    SpuResponse,
    SpuUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["products"])

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe_cell(value: str) -> str:
    """中和 CSV 公式注入：字符串单元格以公式/控制前缀开头时前置单引号。"""
    if value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


@router.post("/spus", response_model=SpuResponse, status_code=201)
async def create_spu(
    body: SpuCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SpuResponse:
    await set_tenant(session, current.tenant_id)
    spu = await service.create_spu(
        session,
        tenant_id=current.tenant_id,
        code=body.code,
        name=body.name,
        category_id=body.category_id,
        i18n=body.i18n,
        cost_price=body.cost_price,
        sale_price=body.sale_price,
        currency=body.currency,
    )
    return SpuResponse.model_validate(spu)


@router.get("/spus", response_model=SpuListResponse)
async def list_spus(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
) -> SpuListResponse:
    await set_tenant(session, current.tenant_id)
    rows, total = await service.list_spus(
        session,
        tenant_id=current.tenant_id,
        page=page,
        page_size=page_size,
        keyword=keyword,
        status=status,
    )
    return SpuListResponse(
        items=[SpuResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/spus/import", response_model=SpuImportResponse)
async def import_spus(
    body: SpuImportRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SpuImportResponse:
    await set_tenant(session, current.tenant_id)
    record = await service.import_spus(
        session,
        tenant_id=current.tenant_id,
        import_key=body.import_key,
        items=body.items,
    )
    return SpuImportResponse(
        import_id=record.id,
        import_key=record.import_key,
        total=record.total,
        succeeded=record.succeeded,
        failed=record.failed,
        failures=[SpuImportFailure.model_validate(item) for item in record.failures],
    )


@router.get("/spus/export")
async def export_spus(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
    keyword: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
) -> Response:
    await set_tenant(session, current.tenant_id)
    rows = await service.export_spus(
        session, tenant_id=current.tenant_id, keyword=keyword, status=status
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "code",
            "name",
            "category_id",
            "status",
            "currency",
            "cost_price",
            "sale_price",
        ]
    )
    for spu in rows:
        writer.writerow(
            [
                str(spu.id),
                _csv_safe_cell(spu.code),
                _csv_safe_cell(spu.name),
                str(spu.category_id) if spu.category_id is not None else "",
                spu.status,
                _csv_safe_cell(spu.currency),
                "" if spu.cost_price is None else str(spu.cost_price),
                "" if spu.sale_price is None else str(spu.sale_price),
            ]
        )
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=spus.csv"},
    )


@router.get("/spus/{spu_id}", response_model=SpuResponse)
async def get_spu(
    spu_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> SpuResponse:
    await set_tenant(session, current.tenant_id)
    spu = await service.get_spu(session, tenant_id=current.tenant_id, spu_id=spu_id)
    return SpuResponse.model_validate(spu)


@router.patch("/spus/{spu_id}", response_model=SpuResponse)
async def update_spu(
    spu_id: UUID,
    body: SpuUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SpuResponse:
    await set_tenant(session, current.tenant_id)
    spu = await service.update_spu(
        session,
        tenant_id=current.tenant_id,
        spu_id=spu_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return SpuResponse.model_validate(spu)


@router.post("/spus/{spu_id}/skus", response_model=SkuResponse, status_code=201)
async def create_sku(
    spu_id: UUID,
    body: SkuCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SkuResponse:
    await set_tenant(session, current.tenant_id)
    sku = await service.create_sku(
        session,
        tenant_id=current.tenant_id,
        spu_id=spu_id,
        code=body.code,
        barcode=body.barcode,
        spec=body.spec,
        cost_price=body.cost_price,
        sale_price=body.sale_price,
        currency=body.currency,
    )
    return SkuResponse.model_validate(sku)


@router.get("/spus/{spu_id}/skus", response_model=list[SkuResponse])
async def list_skus(
    spu_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> list[SkuResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_skus(session, tenant_id=current.tenant_id, spu_id=spu_id)
    return [SkuResponse.model_validate(row) for row in rows]


@router.patch("/skus/{sku_id}", response_model=SkuResponse)
async def update_sku(
    sku_id: UUID,
    body: SkuUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SkuResponse:
    await set_tenant(session, current.tenant_id)
    sku = await service.update_sku(
        session,
        tenant_id=current.tenant_id,
        sku_id=sku_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return SkuResponse.model_validate(sku)


@router.post("/spus/{spu_id}/images", response_model=ProductImageResponse, status_code=201)
async def create_product_image(
    spu_id: UUID,
    body: ProductImageCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> ProductImageResponse:
    await set_tenant(session, current.tenant_id)
    image = await service.create_product_image(
        session,
        tenant_id=current.tenant_id,
        spu_id=spu_id,
        url=body.url,
        kind=body.kind,
        sort=body.sort,
    )
    return ProductImageResponse.model_validate(image)


@router.get("/spus/{spu_id}/images", response_model=list[ProductImageResponse])
async def list_product_images(
    spu_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> list[ProductImageResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_product_images(
        session, tenant_id=current.tenant_id, spu_id=spu_id
    )
    return [ProductImageResponse.model_validate(row) for row in rows]


@router.post("/channel-mappings", response_model=ChannelMappingResponse, status_code=201)
async def create_channel_mapping(
    body: ChannelMappingCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> ChannelMappingResponse:
    await set_tenant(session, current.tenant_id)
    mapping = await service.create_channel_mapping(
        session,
        tenant_id=current.tenant_id,
        spu_id=body.spu_id,
        platform=body.platform,
        channel_fields=body.channel_fields,
    )
    return ChannelMappingResponse.model_validate(mapping)


@router.get("/channel-mappings", response_model=list[ChannelMappingResponse])
async def list_channel_mappings(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
    spu_id: Annotated[UUID | None, Query()] = None,
) -> list[ChannelMappingResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_channel_mappings(
        session, tenant_id=current.tenant_id, spu_id=spu_id
    )
    return [ChannelMappingResponse.model_validate(row) for row in rows]


@router.put("/channel-mappings/{mapping_id}", response_model=ChannelMappingResponse)
async def update_channel_mapping(
    mapping_id: UUID,
    body: ChannelMappingUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> ChannelMappingResponse:
    await set_tenant(session, current.tenant_id)
    mapping = await service.update_channel_mapping(
        session,
        tenant_id=current.tenant_id,
        mapping_id=mapping_id,
        channel_fields=body.channel_fields,
    )
    return ChannelMappingResponse.model_validate(mapping)
