from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_identity import service
from lms_identity.deps import CurrentUser, require_permission
from lms_identity.schemas import AuditLogItem, AuditLogListResponse

router = APIRouter(prefix="/api/v1", tags=["audit"])


@router.get("/audit-logs", response_model=AuditLogListResponse)
async def list_audit_logs(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("audit:read"))],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AuditLogListResponse:
    await set_tenant(session, current.tenant_id)
    rows, total = await service.list_audit_logs(
        session, tenant_id=current.tenant_id, page=page, page_size=page_size
    )
    return AuditLogListResponse(
        items=[
            AuditLogItem(
                id=row.id,
                tenant_id=row.tenant_id,
                actor_id=row.actor_id,
                action=row.action,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                detail=row.detail,
                created_at=row.created_at,
            )
            for row in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
