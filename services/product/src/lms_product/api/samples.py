from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_product import service
from lms_product.schemas import SampleCreate, SampleResponse, SampleUpdate

router = APIRouter(prefix="/api/v1", tags=["samples"])


@router.post(
    "/development-projects/{project_id}/samples",
    response_model=SampleResponse,
    status_code=201,
)
async def create_sample(
    project_id: UUID,
    body: SampleCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SampleResponse:
    await set_tenant(session, current.tenant_id)
    sample = await service.create_sample(
        session,
        tenant_id=current.tenant_id,
        project_id=project_id,
        stage=body.stage,
        result=body.result,
    )
    return SampleResponse.model_validate(sample)


@router.get(
    "/development-projects/{project_id}/samples", response_model=list[SampleResponse]
)
async def list_samples(
    project_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:read"))],
) -> list[SampleResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_samples(
        session, tenant_id=current.tenant_id, project_id=project_id
    )
    return [SampleResponse.model_validate(row) for row in rows]


@router.patch("/samples/{sample_id}", response_model=SampleResponse)
async def update_sample(
    sample_id: UUID,
    body: SampleUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("product:write"))],
) -> SampleResponse:
    await set_tenant(session, current.tenant_id)
    sample = await service.update_sample(
        session,
        tenant_id=current.tenant_id,
        sample_id=sample_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return SampleResponse.model_validate(sample)
