import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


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
