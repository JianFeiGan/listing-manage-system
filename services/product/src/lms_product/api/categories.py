from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_product import service
from lms_product.schemas import (
    AttributeCreate,
    AttributeResponse,
    CategoryCreate,
    CategoryResponse,
)

router = APIRouter(prefix="/api/v1", tags=["categories"])


@router.post("/categories", response_model=CategoryResponse, status_code=201)
async def create_category(
    body: CategoryCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> CategoryResponse:
    await set_tenant(session, current.tenant_id)
    category = await service.create_category(
        session, tenant_id=current.tenant_id, name=body.name, parent_id=body.parent_id
    )
    return CategoryResponse.model_validate(category)


@router.get("/categories", response_model=list[CategoryResponse])
async def list_categories(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> list[CategoryResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_categories(session, tenant_id=current.tenant_id)
    return [CategoryResponse.model_validate(row) for row in rows]


@router.post(
    "/categories/{category_id}/attributes",
    response_model=AttributeResponse,
    status_code=201,
)
async def create_attribute(
    category_id: UUID,
    body: AttributeCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> AttributeResponse:
    await set_tenant(session, current.tenant_id)
    attribute = await service.create_attribute(
        session,
        tenant_id=current.tenant_id,
        category_id=category_id,
        name=body.name,
        attr_type=body.type,
        required=body.required,
    )
    return AttributeResponse.model_validate(attribute)


@router.get(
    "/categories/{category_id}/attributes",
    response_model=list[AttributeResponse],
)
async def list_attributes(
    category_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> list[AttributeResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_attributes(
        session, tenant_id=current.tenant_id, category_id=category_id
    )
    return [AttributeResponse.model_validate(row) for row in rows]
