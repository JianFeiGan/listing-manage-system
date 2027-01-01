from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_product import service
from lms_product.schemas import (
    DevelopmentTaskCreate,
    DevelopmentTaskListResponse,
    DevelopmentTaskResponse,
    DevelopmentTaskUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["development-tasks"])


@router.post("/development-tasks", response_model=DevelopmentTaskResponse, status_code=201)
async def create_development_task(
    body: DevelopmentTaskCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> DevelopmentTaskResponse:
    await set_tenant(session, current.tenant_id)
    task = await service.create_development_task(
        session,
        tenant_id=current.tenant_id,
        project_id=body.project_id,
        title=body.title,
        assignee_id=body.assignee_id,
        due_at=body.due_at,
    )
    return DevelopmentTaskResponse.model_validate(task)


@router.get("/development-tasks", response_model=DevelopmentTaskListResponse)
async def list_development_tasks(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    project_id: Annotated[UUID | None, Query()] = None,
) -> DevelopmentTaskListResponse:
    await set_tenant(session, current.tenant_id)
    rows, total = await service.list_development_tasks(
        session,
        tenant_id=current.tenant_id,
        page=page,
        page_size=page_size,
        project_id=project_id,
    )
    return DevelopmentTaskListResponse(
        items=[DevelopmentTaskResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.patch("/development-tasks/{task_id}", response_model=DevelopmentTaskResponse)
async def update_development_task(
    task_id: UUID,
    body: DevelopmentTaskUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> DevelopmentTaskResponse:
    await set_tenant(session, current.tenant_id)
    task = await service.update_development_task(
        session,
        tenant_id=current.tenant_id,
        task_id=task_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return DevelopmentTaskResponse.model_validate(task)
