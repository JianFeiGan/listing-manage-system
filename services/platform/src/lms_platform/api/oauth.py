from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_platform import oauth, service
from lms_platform.schemas import (
    AuthorizeBody,
    AuthorizeResponse,
    AuthorizeUrlResponse,
)

router = APIRouter(prefix="/api/v1", tags=["oauth"])


@router.get("/shops/{shop_id}/authorize-url", response_model=AuthorizeUrlResponse)
async def get_authorize_url(
    shop_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> AuthorizeUrlResponse:
    await set_tenant(session, current.tenant_id)
    url, state = await oauth.build_authorize_url(
        session, tenant_id=current.tenant_id, shop_id=shop_id
    )
    return AuthorizeUrlResponse(authorize_url=url, state=state)


@router.post("/shops/{shop_id}/authorize", response_model=AuthorizeResponse)
async def complete_authorization(
    shop_id: UUID,
    body: AuthorizeBody,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> AuthorizeResponse:
    await set_tenant(session, current.tenant_id)
    auth = await oauth.complete_authorization(
        session,
        tenant_id=current.tenant_id,
        shop_id=shop_id,
        code=body.code,
        state=body.state,
    )
    return AuthorizeResponse(
        shop_id=auth.shop_id, status=auth.status, expires_at=auth.expires_at
    )


@router.post("/shops/{shop_id}/authorize/refresh", response_model=AuthorizeResponse)
async def refresh_authorization(
    shop_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> AuthorizeResponse:
    await set_tenant(session, current.tenant_id)
    auth = await oauth.refresh_authorization(
        session, tenant_id=current.tenant_id, shop_id=shop_id
    )
    return AuthorizeResponse(
        shop_id=auth.shop_id, status=auth.status, expires_at=auth.expires_at
    )
