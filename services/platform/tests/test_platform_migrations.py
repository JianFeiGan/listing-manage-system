from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PLATFORM_TABLES = {
    "platform_account",
    "shop",
    "credential",
    "authorization",
    "rate_limit_quota",
}


async def test_migration_creates_platform_tables_with_forced_rls(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        tables = set(
            (
                await s.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'platform'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert PLATFORM_TABLES <= tables
        flags = {
            r.relname: (r.relrowsecurity and r.relforcerowsecurity)
            for r in (
                await s.execute(
                    text(
                        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'platform'"
                    )
                )
            ).all()
        }
        assert all(flags[t] for t in PLATFORM_TABLES)
        quals = {
            r.tablename: r.qual
            for r in (
                await s.execute(
                    text(
                        "SELECT tablename, qual FROM pg_policies "
                        "WHERE schemaname = 'platform'"
                    )
                )
            ).all()
        }
        for t in PLATFORM_TABLES:
            assert "app.tenant_id" in quals[t] and "NULLIF" in quals[t]
        tenant_cols = {
            r.table_name: r.is_nullable
            for r in (
                await s.execute(
                    text(
                        "SELECT table_name, is_nullable FROM information_schema.columns "
                        "WHERE table_schema = 'platform' AND column_name = 'tenant_id'"
                    )
                )
            ).all()
        }
        assert all(tenant_cols[t] == "NO" for t in PLATFORM_TABLES)
