from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PRODUCT_TABLES = {
    "development_project", "development_task", "sample", "review_record", "spu", "sku",
    "category", "attribute", "product_image", "channel_mapping",
}


async def test_migration_creates_product_tables_with_forced_rls(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        tables = set((await s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'product'"
        ))).scalars().all())
        assert PRODUCT_TABLES <= tables
        flags = {
            r.relname: (r.relrowsecurity and r.relforcerowsecurity)
            for r in (await s.execute(text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'product'"
            ))).all()
        }
        assert all(flags[t] for t in PRODUCT_TABLES)
        quals = {r.tablename: r.qual for r in (await s.execute(text(
            "SELECT tablename, qual FROM pg_policies WHERE schemaname = 'product'"
        ))).all()}
        for t in PRODUCT_TABLES:
            assert "app.tenant_id" in quals[t] and "NULLIF" in quals[t]
