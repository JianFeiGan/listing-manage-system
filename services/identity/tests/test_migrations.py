from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from lms_shared.db import set_tenant
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

RLS_TABLES = {"tenant_member", "role", "role_permission", "member_role", "audit_log"}


@pytest.mark.asyncio
async def test_migration_creates_tables_and_seeds_permissions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        tables = (await s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'identity'"
        ))).scalars().all()
        assert {"tenant", "user", "tenant_member", "role", "permission",
                "role_permission", "member_role", "audit_log",
                "platform_admin"} <= set(tables)
        codes = (await s.execute(text("SELECT code FROM identity.permission"))).scalars().all()
        assert {"tenant:manage", "user:manage", "role:manage", "audit:read"} <= set(codes)


@pytest.mark.asyncio
async def test_tenant_scoped_tables_have_fail_closed_rls(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        policies = (await s.execute(text(
            "SELECT tablename, qual FROM pg_policies WHERE schemaname = 'identity'"
        ))).all()
        policied = {row.tablename for row in policies}
        assert RLS_TABLES <= policied
        for row in policies:
            if row.tablename in RLS_TABLES:
                assert "app.tenant_id" in row.qual
                assert "true" in row.qual

        flags = (await s.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'identity'"
        ))).all()
        state = {row.relname: row.relrowsecurity and row.relforcerowsecurity for row in flags}
        assert all(state[table] for table in RLS_TABLES)


@pytest.mark.asyncio
async def test_audit_log_is_append_only(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    audit_id = uuid4()
    async with session_factory() as s:
        await s.execute(
            text(
                "INSERT INTO identity.audit_log (id, tenant_id, action, resource_type) "
                "VALUES (:id, :tid, 'test.action', 'test')"
            ),
            {"id": audit_id, "tid": uuid4()},
        )
        await s.commit()

    async with session_factory() as s:
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(
                text("UPDATE identity.audit_log SET action = 'changed' WHERE id = :id"),
                {"id": audit_id},
            )
        await s.rollback()

    async with session_factory() as s:
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(
                text("DELETE FROM identity.audit_log WHERE id = :id"),
                {"id": audit_id},
            )
        await s.rollback()


@pytest.mark.asyncio
async def test_email_uniqueness_is_case_insensitive(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    suffix = uuid4().hex[:8]
    for table in ("user", "platform_admin"):
        async with session_factory() as s:
            indexes = (await s.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname = 'identity' AND tablename = :table"
                ),
                {"table": table},
            )).scalars().all()
            assert any(name.endswith("email_lower") for name in indexes)

            insert_sql = (
                'INSERT INTO identity."' + table + '" '
                "(email, password_hash, name) VALUES (:email, :hash, :name)"
            )
            await s.execute(text(insert_sql), {
                "email": f"case-{table}-{suffix}@x.test",
                "hash": "x",
                "name": "A",
            })
            await s.commit()

        async with session_factory() as s:
            with pytest.raises(DBAPIError, match="email_lower"):
                await s.execute(text(insert_sql), {
                    "email": f"CASE-{table}-{suffix}@X.TEST",
                    "hash": "x",
                    "name": "B",
                })
            await s.rollback()


@pytest.mark.asyncio
async def test_m1_permissions_seeded(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        codes = set((await s.execute(text("SELECT code FROM identity.permission"))).scalars().all())
        assert {"product:read", "product:write", "platform:read", "platform:write"} <= codes


@pytest.mark.asyncio
async def test_supply_permissions_seeded(
    client: AsyncClient,
    provisioned_tenant: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    expected = {"supply:read", "supply:write", "supply:approve"}
    async with session_factory() as s:
        codes = set((await s.execute(text("SELECT code FROM identity.permission"))).scalars().all())
        assert expected <= codes

    # 新建租户的 tenant_admin 角色自动获得 supply 权限码
    async with session_factory() as s:
        await set_tenant(s, UUID(provisioned_tenant["tenant_id"]))
        granted = set((await s.execute(text(
            "SELECT rp.permission_code FROM identity.role_permission rp "
            "JOIN identity.role r ON r.id = rp.role_id "
            "WHERE r.code = 'tenant_admin'"
        ))).scalars().all())
        assert expected <= granted
