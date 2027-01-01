from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

SUPPLY_TABLES = {
    "supplier",
    "sourcing_offer",
    "purchase_order",
    "purchase_order_line",
    "approval_record",
    "purchase_return",
    "purchase_return_line",
    "warehouse",
    "inventory_balance",
    "inventory_ledger",
    "stock_transfer",
    "stock_transfer_line",
    "stock_count",
    "stock_count_line",
    "inventory_reconciliation",
    "inventory_reconciliation_item",
    "inventory_opening_import",
    "logistics_channel",
    "shipment",
    "shipment_item",
    "tracking_event",
}


async def test_supply_migration_creates_ledger_ref_and_tracking_time_indexes(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """设计细化 §4.2：流水按来源单据查询索引 + 物流轨迹按运单时间查询索引。"""
    async with session_factory() as s:
        indexes = set(
            (
                await s.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'supply'")
                )
            )
            .scalars()
            .all()
        )
    assert "ix_supply_inventory_ledger_tenant_ref" in indexes
    assert "ix_supply_tracking_event_tenant_shipment_time" in indexes


async def test_supply_migration_creates_21_tables_with_forced_rls(
    pg_url: str, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    assert len(SUPPLY_TABLES) == 21
    async with session_factory() as s:
        tables = set(
            (
                await s.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'supply'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert tables == SUPPLY_TABLES

        flags = {
            r.relname: (r.relrowsecurity and r.relforcerowsecurity)
            for r in (
                await s.execute(
                    text(
                        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'supply'"
                    )
                )
            ).all()
        }
        for table in SUPPLY_TABLES:
            assert flags.get(table) is True, table

        quals = {
            r.tablename: r.qual
            for r in (
                await s.execute(
                    text("SELECT tablename, qual FROM pg_policies WHERE schemaname = 'supply'")
                )
            ).all()
        }
        for table in SUPPLY_TABLES:
            assert table in quals, table
            assert "app.tenant_id" in quals[table] and "NULLIF" in quals[table], table

    # 版本表在 public schema，受限应用角色无访问权限，用超级用户连接校验
    engine = create_async_engine(pg_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            public_tables = set(
                (
                    await conn.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema = 'public'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert "alembic_version_supply" in public_tables
            assert "alembic_version" not in public_tables
            versions = (
                await conn.execute(text("SELECT version_num FROM public.alembic_version_supply"))
            ).scalars().all()
            assert versions == ["0001_supply_init"]
    finally:
        await engine.dispose()
