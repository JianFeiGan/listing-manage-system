from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_identity import service
from lms_identity.deps import CurrentUser, require_permission
from lms_identity.schemas import (
    MemberCreateRequest,
    MemberResponse,
    MemberRolesResponse,
    MemberRolesUpdateRequest,
    RoleCreateRequest,
    RoleResponse,
)

router = APIRouter(prefix="/api/v1", tags=["rbac"])


@router.post("/roles", response_model=RoleResponse, status_code=201)
async def create_role(
    body: RoleCreateRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("role:manage"))],
) -> RoleResponse:
    await set_tenant(session, current.tenant_id)
    role, permissions = await service.create_role(
        session,
        tenant_id=current.tenant_id,
        actor_id=current.user_id,
        actor_permissions=list(current.permissions),
        code=body.code,
        name=body.name,
        permissions=body.permissions,
    )
    return RoleResponse(id=role.id, code=role.code, name=role.name, permissions=permissions)


@router.post("/members", response_model=MemberResponse, status_code=201)
async def create_member(
    body: MemberCreateRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("user:manage"))],
) -> MemberResponse:
    await set_tenant(session, current.tenant_id)
    user = await service.create_member(
        session,
        tenant_id=current.tenant_id,
        actor_id=current.user_id,
        email=body.email,
        name=body.name,
        password=body.password,
    )
    return MemberResponse(user_id=user.id, email=user.email, name=user.name)


@router.put("/members/{user_id}/roles", response_model=MemberRolesResponse)
async def set_member_roles(
    user_id: UUID,
    body: MemberRolesUpdateRequest,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("role:manage"))],
) -> MemberRolesResponse:
    await set_tenant(session, current.tenant_id)
    role_codes = await service.set_member_roles(
        session,
        tenant_id=current.tenant_id,
        actor_id=current.user_id,
        actor_permissions=list(current.permissions),
        user_id=user_id,
        role_codes=body.role_codes,
    )
    return MemberRolesResponse(user_id=user_id, role_codes=role_codes)
