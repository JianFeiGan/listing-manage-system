from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class PlatformLoginRequest(BaseModel):
    email: str
    password: str


class PlatformTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TenantCreateRequest(BaseModel):
    tenant_name: str = Field(min_length=1, max_length=200)
    tenant_slug: str = Field(min_length=1, max_length=100)
    admin_email: str
    admin_password: str = Field(min_length=1)
    admin_name: str = Field(min_length=1, max_length=200)


class TenantCreateResponse(BaseModel):
    tenant_id: UUID


class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_slug: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    user_id: UUID
    tenant_id: UUID
    email: str
    name: str
    roles: list[str]
    permissions: list[str]


class RoleCreateRequest(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    permissions: list[str] = Field(default_factory=list)


class RoleResponse(BaseModel):
    id: UUID
    code: str
    name: str
    permissions: list[str]


class MemberCreateRequest(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1)


class MemberResponse(BaseModel):
    user_id: UUID
    email: str
    name: str


class MemberRolesUpdateRequest(BaseModel):
    role_codes: list[str] = Field(default_factory=list)


class MemberRolesResponse(BaseModel):
    user_id: UUID
    role_codes: list[str]


class AuditLogItem(BaseModel):
    id: UUID
    tenant_id: UUID
    actor_id: UUID | None
    action: str
    resource_type: str
    resource_id: UUID | None
    detail: dict[str, Any]
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: list[AuditLogItem]
    total: int
    page: int
    page_size: int
