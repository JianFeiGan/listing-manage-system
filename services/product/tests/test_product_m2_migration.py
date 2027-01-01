from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


async def test_product_m2_migration_adds_columns_and_import_table(
    pg_url: str, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    # 版本表在 public schema，受限应用角色无访问权限，用超级用户连接校验
    engine = create_async_engine(pg_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            versions = (
                await conn.execute(text("SELECT version_num FROM public.alembic_version_product"))
            ).scalars().all()
            assert versions == ["0002_product_m1_fields"]
    finally:
        await engine.dispose()

    async with session_factory() as s:
        columns: dict[str, set[str]] = {}
        for table in ("spu", "sku", "spu_import_record"):
            columns[table] = set(
                (
                    await s.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = 'product' AND table_name = :table"
                        ),
                        {"table": table},
                    )
                )
                .scalars()
                .all()
            )
        assert {"i18n", "cost_price", "sale_price", "currency"} <= columns["spu"]
        assert {"cost_price", "sale_price", "currency"} <= columns["sku"]
        assert {
            "id",
            "tenant_id",
            "import_key",
            "total",
            "succeeded",
            "failed",
            "failures",
            "created_at",
        } <= columns["spu_import_record"]

        flags = (
            await s.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'product' AND c.relname = 'spu_import_record'"
                )
            )
        ).one()
        assert flags.relrowsecurity and flags.relforcerowsecurity
        qual = (
            await s.execute(
                text(
                    "SELECT qual FROM pg_policies "
                    "WHERE schemaname = 'product' AND tablename = 'spu_import_record'"
                )
            )
        ).scalar_one()
        assert "app.tenant_id" in qual and "NULLIF" in qual
