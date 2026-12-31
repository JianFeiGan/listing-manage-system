from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from fastapi import Request
from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from lms_shared.errors import ConflictError, UnauthenticatedError
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State

from lms_identity.models import (
    AuditLog,
    MemberRole,
    PlatformAdmin,
    Role,
    RolePermission,
    Tenant,
    TenantMember,
    User,
)
from lms_identity.security import (
    create_access_token,
    hash_password,
    verify_password,
)

TENANT_ADMIN_ROLE = "tenant_admin"
TENANT_ADMIN_PERMISSIONS = (
    "tenant:manage",
    "user:manage",
    "role:manage",
    "audit:read",
)


def _session_factory_for(state: State) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] | None = getattr(state, "session_factory", None)
    if factory is None:
        settings = BaseServiceSettings()  # type: ignore[call-arg]
        engine = create_engine(settings.database_url, enforce_rls_role=False)
        state.engine = engine
        factory = create_session_factory(engine)
        state.session_factory = factory
    return factory


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = _session_factory_for(request.app.state)
    async with factory() as session:
        yield session


@dataclass(frozen=True)
class TenantLoginResult:
    user: User
    tenant: Tenant
    roles: list[str]
    permissions: list[str]


@dataclass(frozen=True)
class MemberProfile:
    user_id: UUID
    tenant_id: UUID
    email: str
    name: str
    roles: list[str]
    permissions: list[str]


async def _load_member_access(
    session: AsyncSession, *, tenant_id: UUID, user_id: UUID
) -> tuple[list[str], list[str]] | None:
    member = (
        await session.execute(
            select(TenantMember).where(
                TenantMember.tenant_id == tenant_id, TenantMember.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        return None
    role_rows = (
        await session.execute(
            select(Role.code)
            .join(MemberRole, MemberRole.role_id == Role.id)
            .where(MemberRole.tenant_id == tenant_id, MemberRole.member_id == member.id)
        )
    ).scalars().all()
    permission_rows = (
        await session.execute(
            select(RolePermission.permission_code)
            .join(
                MemberRole,
                and_(
                    MemberRole.role_id == RolePermission.role_id,
                    MemberRole.tenant_id == RolePermission.tenant_id,
                ),
            )
            .where(MemberRole.tenant_id == tenant_id, MemberRole.member_id == member.id)
            .distinct()
        )
    ).scalars().all()
    return sorted(set(role_rows)), sorted(set(permission_rows))


async def platform_login(session: AsyncSession, *, email: str, password: str) -> PlatformAdmin:
    admin = (
        await session.execute(
            select(PlatformAdmin).where(func.lower(PlatformAdmin.email) == email.lower())
        )
    ).scalar_one_or_none()
    if admin is None or not verify_password(password, admin.password_hash):
        raise UnauthenticatedError("邮箱或密码错误")
    return admin


async def create_tenant(
    session: AsyncSession,
    *,
    tenant_name: str,
    tenant_slug: str,
    admin_email: str,
    admin_password: str,
    admin_name: str,
    actor_id: UUID | None,
) -> UUID:
    slug_exists = (
        await session.execute(select(Tenant.id).where(Tenant.slug == tenant_slug))
    ).scalar_one_or_none()
    if slug_exists is not None:
        raise ConflictError("租户 slug 已存在")
    email_exists = (
        await session.execute(
            select(User.id).where(func.lower(User.email) == admin_email.lower())
        )
    ).scalar_one_or_none()
    if email_exists is not None:
        raise ConflictError("邮箱已被使用")

    tenant = Tenant(name=tenant_name, slug=tenant_slug)
    session.add(tenant)
    await session.flush()

    user = User(
        email=admin_email,
        password_hash=hash_password(admin_password),
        name=admin_name,
    )
    session.add(user)
    await session.flush()

    member = TenantMember(tenant_id=tenant.id, user_id=user.id)
    session.add(member)
    await session.flush()

    role = Role(tenant_id=tenant.id, code=TENANT_ADMIN_ROLE, name="租户管理员")
    session.add(role)
    await session.flush()

    session.add_all(
        [
            RolePermission(
                tenant_id=tenant.id, role_id=role.id, permission_code=code
            )
            for code in TENANT_ADMIN_PERMISSIONS
        ]
    )
    session.add(MemberRole(tenant_id=tenant.id, member_id=member.id, role_id=role.id))
    session.add(
        AuditLog(
            tenant_id=tenant.id,
            actor_id=actor_id,
            action="platform.tenant.created",
            resource_type="tenant",
            resource_id=tenant.id,
            detail={"slug": tenant_slug},
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("租户 slug 或邮箱已存在") from exc
    return tenant.id


async def login(
    session: AsyncSession, *, email: str, password: str, tenant_slug: str
) -> TenantLoginResult:
    tenant = (
        await session.execute(select(Tenant).where(Tenant.slug == tenant_slug))
    ).scalar_one_or_none()
    user = (
        await session.execute(select(User).where(func.lower(User.email) == email.lower()))
    ).scalar_one_or_none()
    if (
        tenant is None
        or user is None
        or not verify_password(password, user.password_hash)
    ):
        raise UnauthenticatedError("邮箱、密码或租户错误")
    access = await _load_member_access(session, tenant_id=tenant.id, user_id=user.id)
    if access is None:
        raise UnauthenticatedError("邮箱、密码或租户错误")
    roles, permissions = access
    return TenantLoginResult(user=user, tenant=tenant, roles=roles, permissions=permissions)


async def issue_access_token(
    session: AsyncSession, *, user_id: UUID, tenant_id: UUID
) -> str:
    user = await session.get(User, user_id)
    if user is None:
        raise UnauthenticatedError("用户不存在")
    access = await _load_member_access(session, tenant_id=tenant_id, user_id=user_id)
    if access is None:
        raise UnauthenticatedError("用户不属于该租户")
    _, permissions = access
    return create_access_token(
        user_id=user_id, tenant_id=tenant_id, permissions=permissions
    )


async def get_me(
    session: AsyncSession, *, user_id: UUID, tenant_id: UUID
) -> MemberProfile:
    user = await session.get(User, user_id)
    if user is None:
        raise UnauthenticatedError("用户不存在")
    access = await _load_member_access(session, tenant_id=tenant_id, user_id=user_id)
    if access is None:
        raise UnauthenticatedError("用户不属于该租户")
    roles, permissions = access
    return MemberProfile(
        user_id=user.id,
        tenant_id=tenant_id,
        email=user.email,
        name=user.name,
        roles=roles,
        permissions=permissions,
    )
