from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from lms_shared.errors import PermissionDeniedError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_identity import service
from lms_identity.schemas import (
    PlatformLoginRequest,
    PlatformTokenResponse,
    TenantCreateRequest,
    TenantCreateResponse,
)
from lms_identity.security import (
    TokenPayload,
    create_platform_token,
    decode_token,
    parse_bearer_token,
)

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])


def require_platform_token(
    authorization: Annotated[str | None, Header()] = None,
) -> TokenPayload:
    payload = decode_token(parse_bearer_token(authorization))
    if payload.type != "access" or payload.scope != "platform":
        raise PermissionDeniedError("需要平台管理员令牌")
    return payload


@router.post("/auth/login", response_model=PlatformTokenResponse)
async def platform_login(
    body: PlatformLoginRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
) -> PlatformTokenResponse:
    admin = await service.platform_login(
        session, email=body.email, password=body.password
    )
    return PlatformTokenResponse(access_token=create_platform_token(admin_id=admin.id))


@router.post("/tenants", response_model=TenantCreateResponse, status_code=201)
async def create_tenant(
    body: TenantCreateRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    admin: Annotated[TokenPayload, Depends(require_platform_token)],
) -> TenantCreateResponse:
    tenant_id = await service.create_tenant(
        session,
        tenant_name=body.tenant_name,
        tenant_slug=body.tenant_slug,
        admin_email=body.admin_email,
        admin_password=body.admin_password,
        admin_name=body.admin_name,
        actor_id=admin.sub,
    )
    return TenantCreateResponse(tenant_id=tenant_id)
