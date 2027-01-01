from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

ROOT = Path(__file__).resolve().parents[2]
APP_DB_USER = "app_user"
APP_DB_PASSWORD = "password"

# 同一共享库依次执行 shared / identity / worker / plugin-runner / product / platform / supply
# 七个服务的迁移
MIGRATION_INIS = (
    "packages/shared/alembic.ini",
    "services/identity/alembic.ini",
    "services/worker/alembic.ini",
    "services/plugin-runner/alembic.ini",
    "services/product/alembic.ini",
    "services/platform/alembic.ini",
    "services/supply/alembic.ini",
)


async def _create_app_role(admin_url: str) -> None:
    """迁移前创建受限应用角色（模拟 compose 的 init.sql 先行创建）。"""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    f"CREATE ROLE {APP_DB_USER} LOGIN PASSWORD '{APP_DB_PASSWORD}' "
                    "NOSUPERUSER NOBYPASSRLS"
                )
            )
    finally:
        await engine.dispose()


async def _assert_app_user_grants(admin_url: str) -> None:
    """以 app_user 连接校验各 schema/表的 DML 授权与可查询性。"""
    app_url = (
        make_url(admin_url)
        .set(username=APP_DB_USER, password=APP_DB_PASSWORD)
        .render_as_string(hide_password=False)
    )
    engine = create_async_engine(app_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            checks = {
                "identity schema": "SELECT has_schema_privilege('app_user', 'identity', 'USAGE')",
                "identity.tenant SELECT": (
                    "SELECT has_table_privilege('app_user', 'identity.tenant', 'SELECT')"
                ),
                "worker.processed_event SELECT": (
                    "SELECT has_table_privilege('app_user', 'worker.processed_event', 'SELECT')"
                ),
                "plugin.tenant_plugin SELECT": (
                    "SELECT has_table_privilege('app_user', 'plugin.tenant_plugin', 'SELECT')"
                ),
                "shared schema": "SELECT has_schema_privilege('app_user', 'shared', 'USAGE')",
                "shared.outbox SELECT": (
                    "SELECT has_table_privilege('app_user', 'shared.outbox', 'SELECT')"
                ),
                "product schema": "SELECT has_schema_privilege('app_user', 'product', 'USAGE')",
                "platform schema": (
                    "SELECT has_schema_privilege('app_user', 'platform', 'USAGE')"
                ),
                "product.spu SELECT": (
                    "SELECT has_table_privilege('app_user', 'product.spu', 'SELECT')"
                ),
                "product.spu INSERT": (
                    "SELECT has_table_privilege('app_user', 'product.spu', 'INSERT')"
                ),
                "supply.inventory_balance SELECT": (
                    "SELECT has_table_privilege('app_user', "
                    "'supply.inventory_balance', 'SELECT')"
                ),
                "supply.inventory_ledger INSERT": (
                    "SELECT has_table_privilege('app_user', "
                    "'supply.inventory_ledger', 'INSERT')"
                ),
                "platform.shop SELECT": (
                    "SELECT has_table_privilege('app_user', 'platform.shop', 'SELECT')"
                ),
                "platform.shop INSERT": (
                    "SELECT has_table_privilege('app_user', 'platform.shop', 'INSERT')"
                ),
            }
            for label, sql in checks.items():
                assert (await conn.execute(text(sql))).scalar_one() is True, label

            # inventory_ledger 为 append-only 账本：app_user 不得拥有 UPDATE / DELETE 权限
            assert (
                await conn.execute(
                    text(
                        "SELECT has_table_privilege('app_user', "
                        "'supply.inventory_ledger', 'UPDATE')"
                    )
                )
            ).scalar_one() is False
            assert (
                await conn.execute(
                    text(
                        "SELECT has_table_privilege('app_user', "
                        "'supply.inventory_ledger', 'DELETE')"
                    )
                )
            ).scalar_one() is False

            # 实际查询不报权限错误（空表返回 0 行）
            for table in (
                "identity.tenant",
                "worker.processed_event",
                "plugin.tenant_plugin",
                "shared.outbox",
                "product.spu",
                "platform.shop",
            ):
                count = (
                    await conn.execute(text(f"SELECT count(*) FROM {table}"))
                ).scalar_one()
                assert count == 0, table
    finally:
        await engine.dispose()


async def _assert_version_tables(admin_url: str) -> None:
    """七个服务各自独立的 alembic 版本表都存在且各有一条 head 记录。"""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            tables = (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            ).scalars().all()
            version_tables = {
                "alembic_version_shared": "0001_shared_init",
                "alembic_version_identity": "0003_supply_permissions",
                "alembic_version_worker": "0001_worker_init",
                "alembic_version_plugin_runner": "0001_plugin_init",
                "alembic_version_product": "0002_product_m1_fields",
                "alembic_version_supply": "0001_supply_init",
                "alembic_version_platform": "0001_platform_init",
            }
            assert set(version_tables) <= set(tables)
            for table, revision in version_tables.items():
                rows = (
                    await conn.execute(text(f"SELECT version_num FROM public.{table}"))
                ).scalars().all()
                assert rows == [revision], (table, rows)
    finally:
        await engine.dispose()


def test_all_services_migrate_on_one_database_with_app_user_grants(
    monkeypatch,
) -> None:
    """复现 C1：同一共享库连续执行七个迁移必须成功，且 app_user 有 DML 权限。"""
    with PostgresContainer("postgres:16-alpine") as pg:
        admin_url = pg.get_connection_url().replace(
            "postgresql+psycopg2", "postgresql+asyncpg"
        )
        monkeypatch.setenv("DATABASE_URL", admin_url)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
        monkeypatch.setenv("JWT_SECRET", "contract-test-secret")

        asyncio.run(_create_app_role(admin_url))
        # 用子进程执行 alembic，避免 alembic env 污染本进程的 metadata 与日志配置
        for ini_path in MIGRATION_INIS:
            subprocess.run(
                [sys.executable, "-m", "alembic", "-c", str(ROOT / ini_path), "upgrade", "head"],
                check=True,
            )

        asyncio.run(_assert_app_user_grants(admin_url))
        asyncio.run(_assert_version_tables(admin_url))
