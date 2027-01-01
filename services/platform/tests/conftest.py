from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

# 必须在 import 任何 lms_platform 模块之前设置加密密钥环境变量
os.environ.setdefault("CREDENTIAL_ENCRYPTION_KEY", "PkODj3vZVBuTFtMWKib-uzzRzlB1v0ZXofb7C9Q_opY=")

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from lms_shared.config import BaseServiceSettings
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

PLATFORM_DIR = Path(__file__).resolve().parents[1]
APP_DB_USER = "app_user"
APP_DB_PASSWORD = "platform_app_password"

# 清理时按依赖逆序排列的全部 platform 业务表
BUSINESS_TABLES_SQL = (
    "platform.authorization, platform.rate_limit_quota, "
    "platform.credential, platform.shop, "
    "platform.platform_account"
)


async def _create_app_role(admin_url: str) -> None:
    """创建受 RLS 约束的应用角色并授予 platform schema 读写权限。"""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(f"CREATE ROLE {APP_DB_USER} LOGIN PASSWORD '{APP_DB_PASSWORD}'")
            )
            await conn.execute(
                text("GRANT USAGE ON SCHEMA platform TO app_user")
            )
            await conn.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES "
                    "IN SCHEMA platform TO " + APP_DB_USER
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
    """设置最小环境变量并把 platform 迁移升级到 head，再改用受限角色连接。"""
    env = {
        "DATABASE_URL": pg_url,
        "REDIS_URL": "redis://localhost:6379/0",
        "RABBITMQ_URL": "amqp://guest:guest@localhost:5672/",
        "JWT_SECRET": "product-test-jwt-secret-0123456789abcdef",
        "CREDENTIAL_ENCRYPTION_KEY": os.environ["CREDENTIAL_ENCRYPTION_KEY"],
    }
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        # 用子进程执行迁移：避免 alembic env / fileConfig 污染本进程的 metadata 与日志配置。
        subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(PLATFORM_DIR / "alembic.ini"),
                "upgrade",
                "head",
            ],
            check=True,
        )
        # 迁移后用超级用户创建受限角色，并让应用服务使用受限角色连接（RLS 生效）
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


@pytest.fixture(scope="session")
def session_factory(migrated_db: str) -> async_sessionmaker[AsyncSession]:
    # 每个测试使用独立事件循环，NullPool 避免跨 loop 复用 asyncpg 连接
    engine = create_async_engine(migrated_db, poolclass=NullPool)
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
async def _truncate_business_tables(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """每个测试前清空 platform 全部业务表。"""
    async with session_factory() as s:
        await s.execute(text(f"TRUNCATE {BUSINESS_TABLES_SQL} CASCADE"))
        await s.commit()


@pytest.fixture
async def client(migrated_db: str) -> AsyncIterator[AsyncClient]:
    # 延迟导入：避免在 collection 阶段把 platform 模型注册进共享 Base.metadata
    from lms_platform.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    engine = getattr(app.state, "engine", None)
    if engine is not None:
        await engine.dispose()
    app.state.engine = None
    app.state.session_factory = None


def _encode_access_token(*, tenant_id: UUID, permissions: tuple[str, ...]) -> str:
    """本地签发访问令牌（与 identity 签发格式一致），不调用 identity 服务。"""
    settings = BaseServiceSettings()  # type: ignore[call-arg]
    now = datetime.now(UTC)
    claims = {
        "sub": str(uuid4()),
        "tenant_id": str(tenant_id),
        "type": "access",
        "permissions": list(permissions),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_ttl_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


@pytest.fixture
def make_auth(migrated_db: str) -> Callable[..., dict[str, str]]:
    """生成指定租户与权限的 Authorization 请求头。"""

    def _factory(
        tenant_id: UUID,
        permissions: tuple[str, ...] = ("platform:read", "platform:write"),
    ) -> dict[str, str]:
        token = _encode_access_token(tenant_id=tenant_id, permissions=permissions)
        return {"Authorization": f"Bearer {token}"}

    return _factory
