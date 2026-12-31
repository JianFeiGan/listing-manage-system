from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """所有 ORM 模型的公共基类。"""


def create_engine(database_url: str) -> AsyncEngine:
    """创建异步数据库引擎。"""
    return create_async_engine(database_url, pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """基于引擎创建异步会话工厂。"""
    return async_sessionmaker(engine, expire_on_commit=False)


async def set_tenant(session: AsyncSession, tenant_id: UUID) -> None:
    """在当前事务内设置租户上下文，供 PostgreSQL RLS 策略过滤。"""
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tid, true)"),
        {"tid": str(tenant_id)},
    )


async def assert_rls_role(session: AsyncSession) -> None:
    """校验当前数据库角色无法绕过 RLS（非超级用户、无 BYPASSRLS）。"""
    row = (
        await session.execute(
            text(
                "SELECT current_user AS role, rolsuper, rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
    ).one()
    reasons: list[str] = []
    if row.rolsuper:
        reasons.append("superuser")
    if row.rolbypassrls:
        reasons.append("BYPASSRLS")
    if reasons:
        raise RuntimeError(
            f"数据库角色 {row.role} 可绕过 RLS（{', '.join(reasons)}），请使用受限角色连接"
        )
