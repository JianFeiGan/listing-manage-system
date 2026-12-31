from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

# 登录角色（session_user）本身或其成员角色可绕过 RLS 时命中
_FORBIDDEN_RLS_ROLES_SQL = (
    "SELECT r.rolname FROM pg_roles r "
    "WHERE (r.rolsuper OR r.rolbypassrls) "
    "AND pg_has_role(session_user, r.oid, 'MEMBER')"
)


class Base(DeclarativeBase):
    """所有 ORM 模型的公共基类。"""


def _on_connect(dbapi_connection: Any, connection_record: Any) -> None:
    """建立连接时校验登录角色及其成员角色不能绕过 RLS。"""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(_FORBIDDEN_RLS_ROLES_SQL)
        roles = [str(row[0]) for row in cursor.fetchall()]
    finally:
        cursor.close()
    if roles:
        raise RuntimeError(
            f"数据库连接角色可绕过 RLS（命中角色：{', '.join(roles)}），"
            "请使用受限角色连接，或显式 enforce_rls_role=False"
        )


def create_engine(database_url: str, *, enforce_rls_role: bool = True) -> AsyncEngine:
    """创建异步数据库引擎；默认在连接时校验角色不能绕过 RLS。"""
    engine = create_async_engine(database_url, pool_pre_ping=True)
    if enforce_rls_role:
        event.listen(engine.sync_engine, "connect", _on_connect)
    return engine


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
    """校验登录角色及其成员角色均无法绕过 RLS（非 superuser / 无 BYPASSRLS）。"""
    roles = list((await session.execute(text(_FORBIDDEN_RLS_ROLES_SQL))).scalars().all())
    if roles:
        raise RuntimeError(
            f"数据库角色可绕过 RLS（命中角色：{', '.join(str(r) for r in roles)}），"
            "请使用受限角色连接"
        )
