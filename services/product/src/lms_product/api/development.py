from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_product import service
from lms_product.schemas import (
    DevelopmentProjectCreate,
    DevelopmentProjectListResponse,
    DevelopmentProjectResponse,
    DevelopmentProjectUpdate,
    ReviewRecordResponse,
    TransitionRequest,
    TransitionResponse,
)

router = APIRouter(prefix="/api/v1", tags=["development-projects"])


@router.post(
    "/development-projects", response_model=DevelopmentProjectResponse, status_code=201
)
async def create_development_project(
    body: DevelopmentProjectCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> DevelopmentProjectResponse:
    await set_tenant(session, current.tenant_id)
    project = await service.create_development_project(
        session,
        tenant_id=current.tenant_id,
        name=body.name,
        target_market=body.target_market,
        target_platform=body.target_platform,
        target_cost=body.target_cost,
        target_price=body.target_price,
        owner_id=body.owner_id,
    )
    return DevelopmentProjectResponse.model_validate(project)


@router.get("/development-projects", response_model=DevelopmentProjectListResponse)
async def list_development_projects(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
) -> DevelopmentProjectListResponse:
    await set_tenant(session, current.tenant_id)
    rows, total = await service.list_development_projects(
        session,
        tenant_id=current.tenant_id,
        page=page,
        page_size=page_size,
        keyword=keyword,
        status=status,
    )
    return DevelopmentProjectListResponse(
        items=[DevelopmentProjectResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/development-projects/{project_id}", response_model=DevelopmentProjectResponse)
async def get_development_project(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> DevelopmentProjectResponse:
    await set_tenant(session, current.tenant_id)
    project = await service.get_development_project(
        session, tenant_id=current.tenant_id, project_id=project_id
    )
    return DevelopmentProjectResponse.model_validate(project)


@router.patch("/development-projects/{project_id}", response_model=DevelopmentProjectResponse)
async def update_development_project(
    project_id: UUID,
    body: DevelopmentProjectUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> DevelopmentProjectResponse:
    await set_tenant(session, current.tenant_id)
    project = await service.update_development_project(
        session,
        tenant_id=current.tenant_id,
        project_id=project_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return DevelopmentProjectResponse.model_validate(project)


@router.post(
    "/development-projects/{project_id}/transitions", response_model=TransitionResponse
)
async def transition_development_project(
    project_id: UUID,
    body: TransitionRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> TransitionResponse:
    await set_tenant(session, current.tenant_id)
    project, spu_id, sku_ids = await service.transition_development_project(
        session,
        tenant_id=current.tenant_id,
        project_id=project_id,
        actor_id=current.user_id,
        action=body.action,
        comment=body.comment,
        spu_code=body.spu_code,
        spu_name=body.spu_name,
        sku_codes=body.sku_codes,
    )
    response = TransitionResponse.model_validate(project)
    return response.model_copy(update={"spu_id": spu_id, "sku_ids": sku_ids})


@router.get(
    "/development-projects/{project_id}/reviews", response_model=list[ReviewRecordResponse]
)
async def list_review_records(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> list[ReviewRecordResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_review_records(
        session, tenant_id=current.tenant_id, project_id=project_id
    )
    return [ReviewRecordResponse.model_validate(row) for row in rows]
