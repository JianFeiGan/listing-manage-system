from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from lms_shared.errors import UnauthenticatedError
from sqlalchemy.ext.asyncio import AsyncSession

from lms_identity import service
from lms_identity.schemas import (
    LoginRequest,
    MeResponse,
    RefreshRequest,
    RefreshResponse,
    TokenResponse,
)
from lms_identity.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    parse_bearer_token,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
) -> TokenResponse:
    result = await service.login(
        session,
        email=body.email,
        password=body.password,
        tenant_slug=body.tenant_slug,
    )
    return TokenResponse(
        access_token=create_access_token(
            user_id=result.user.id,
            tenant_id=result.tenant.id,
            permissions=result.permissions,
        ),
        refresh_token=create_refresh_token(
            user_id=result.user.id, tenant_id=result.tenant.id
        ),
    )


@router.post("/refresh", response_model=RefreshResponse)
async def refresh(
    body: RefreshRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
) -> RefreshResponse:
    payload = decode_token(body.refresh_token)
    if payload.type != "refresh" or payload.tenant_id is None:
        raise UnauthenticatedError("需要有效的刷新令牌")
    access_token = await service.issue_access_token(
        session, user_id=payload.sub, tenant_id=payload.tenant_id
    )
    return RefreshResponse(access_token=access_token)


@router.get("/me", response_model=MeResponse)
async def me(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> MeResponse:
    payload = decode_token(parse_bearer_token(authorization))
    if payload.type != "access" or payload.scope is not None or payload.tenant_id is None:
        raise UnauthenticatedError("需要有效的访问令牌")
    profile = await service.get_me(
        session, user_id=payload.sub, tenant_id=payload.tenant_id
    )
    return MeResponse(
        user_id=profile.user_id,
        tenant_id=profile.tenant_id,
        email=profile.email,
        name=profile.name,
        roles=profile.roles,
        permissions=profile.permissions,
    )
