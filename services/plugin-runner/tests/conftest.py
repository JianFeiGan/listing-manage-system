from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from lms_plugin_sdk.manifest import ExtensionPointSpec, PluginManifest
from lms_shared.db import create_engine, create_session_factory
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

RUNNER_DIR = Path(__file__).resolve().parents[1]
APP_DB_USER = "app_user"
APP_DB_PASSWORD = "plugin_app_password"
TENANT_ID = uuid4()


async def _create_app_role(admin_url: str) -> None:
    """创建受 RLS 约束的应用角色并授予 plugin schema 读写权限。"""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(f"CREATE ROLE {APP_DB_USER} LOGIN PASSWORD '{APP_DB_PASSWORD}'")
            )
            await conn.execute(text(f"GRANT USAGE ON SCHEMA plugin TO {APP_DB_USER}"))
            await conn.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES "
                    f"IN SCHEMA plugin TO {APP_DB_USER}"
                )
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg.get_connection_url().replace("postgresql+psycopg2", "postgresql+asyncpg")


@pytest.fixture(scope="session")
def migrated_db(pg_url: str) -> Iterator[str]:
    """设置最小环境变量并把 plugin 迁移升级到 head，再改用受限角色连接。"""
    env = {
        "DATABASE_URL": pg_url,
        "REDIS_URL": "redis://localhost:6379/0",
        "RABBITMQ_URL": "amqp://guest:guest@localhost:5672/",
        "JWT_SECRET": "plugin-runner-test-secret",
    }
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        config = Config(str(RUNNER_DIR / "alembic.ini"))
        config.set_main_option("script_location", str(RUNNER_DIR / "alembic"))
        command.upgrade(config, "head")
        asyncio.run(_create_app_role(pg_url))
        app_url = (
            make_url(pg_url)
            .set(username=APP_DB_USER, password=APP_DB_PASSWORD)
            .render_as_string(hide_password=False)
        )
        os.environ["DATABASE_URL"] = app_url
        yield app_url
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@pytest.fixture
async def session_factory(
    migrated_db: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # 每个测试使用独立事件循环与独立引擎，避免跨 loop 复用 asyncpg 连接；
    # create_engine 默认 enforce_rls_role=True，校验受限角色 app_user 无法绕过 RLS
    engine = create_engine(migrated_db)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
async def _truncate_plugin_tables(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """每个测试前清空 plugin 表。"""
    async with session_factory() as s:
        await s.execute(
            text(
                "TRUNCATE plugin.plugin_execution_log, plugin.tenant_plugin, "
                "plugin.plugin_version, plugin.plugin CASCADE"
            )
        )
        await s.commit()


@pytest.fixture
async def client(migrated_db: str) -> AsyncIterator[AsyncClient]:
    # 延迟导入：避免在 collection 阶段把 plugin-runner 模型注册进共享 Base.metadata
    from lms_plugin_runner.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Tenant-Id": str(TENANT_ID)},
    ) as c:
        yield c
    engine = getattr(app.state, "engine", None)
    if engine is not None:
        await engine.dispose()
    app.state.engine = None
    app.state.session_factory = None


@pytest.fixture
def hello_manifest() -> dict[str, Any]:
    return PluginManifest(
        id="hello-world",
        name="Hello World",
        version="1.0.0",
        extension_points=[
            ExtensionPointSpec(
                id="demo.echo",
                type="sync",
                handler="lms_plugin_runner.hello_world:echo",
                timeout_ms=1000,
            )
        ],
    ).model_dump()


@pytest.fixture
def slow_manifest() -> dict[str, Any]:
    return PluginManifest(
        id="slow",
        name="Slow",
        version="1.0.0",
        extension_points=[
            ExtensionPointSpec(
                id="demo.slow",
                type="sync",
                handler="lms_plugin_runner.slow:run",
                timeout_ms=200,
            )
        ],
    ).model_dump()


@pytest.fixture
def error_manifest() -> dict[str, Any]:
    return PluginManifest(
        id="boom",
        name="Boom",
        version="1.0.0",
        extension_points=[
            ExtensionPointSpec(
                id="demo.echo",
                type="sync",
                handler="lms_plugin_runner.hello_world:boom",
                timeout_ms=1000,
            )
        ],
    ).model_dump()
