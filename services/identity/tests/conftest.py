import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from lms_identity.security import hash_password
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

IDENTITY_DIR = Path(__file__).resolve().parents[1]
SHARED_DIR = Path(__file__).resolve().parents[3] / "packages" / "shared"

PLATFORM_ADMIN_EMAIL = "root@lms.test"
ACME_PASSWORD = "secret123"
APP_DB_USER = "app_user"
APP_DB_PASSWORD = "app_user_pw"

ACME_BODY: dict[str, Any] = {
    "tenant_name": "Acme",
    "tenant_slug": "acme",
    "admin_email": "boss@acme.test",
    "admin_password": ACME_PASSWORD,
    "admin_name": "Boss",
}


async def _create_app_role(admin_url: str) -> None:
    """创建受 RLS 约束的应用角色并授予 identity schema 读写权限。"""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    f"CREATE ROLE {APP_DB_USER} LOGIN PASSWORD '{APP_DB_PASSWORD}'"
                )
            )
            await conn.execute(
                text(f"GRANT USAGE ON SCHEMA identity TO {APP_DB_USER}")
            )
            await conn.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA identity "
                    f"TO {APP_DB_USER}"
                )
            )
            # outbox 位于 shared schema，应用角色同样需要读写/清理权限
            await conn.execute(
                text(f"GRANT USAGE ON SCHEMA shared TO {APP_DB_USER}")
            )
            await conn.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES "
                    f"IN SCHEMA shared TO {APP_DB_USER}"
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
    """设置最小环境变量并把 identity 迁移升级到 head。"""
    env = {
        "DATABASE_URL": pg_url,
        "REDIS_URL": "redis://localhost:6379/0",
        "RABBITMQ_URL": "amqp://guest:guest@localhost:5672/",
        "JWT_SECRET": "test-only-jwt-secret-padding-jwt-test-key",
    }
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        # 用子进程执行迁移：避免 alembic env / fileConfig 污染本进程的 metadata 与日志配置。
        # identity 业务事件写入 shared.outbox，先升级共享 schema 迁移。
        for ini_dir in (SHARED_DIR, IDENTITY_DIR):
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "alembic",
                    "-c",
                    str(ini_dir / "alembic.ini"),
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
        yield pg_url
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
async def _truncate_identity_tables(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """每个测试前清空 identity 业务表（保留 permission 种子）。"""
    async with session_factory() as s:
        await s.execute(text(
            "TRUNCATE identity.member_role, identity.role_permission, identity.role, "
            "identity.tenant_member, identity.audit_log, identity.\"user\", "
            "identity.tenant, identity.\"platform_admin\", shared.outbox CASCADE"
        ))
        await s.commit()


@pytest.fixture
async def client(migrated_db: str) -> AsyncIterator[AsyncClient]:
    # 延迟导入：避免在 collection 阶段把 identity 模型注册进共享 Base.metadata，
    # 影响其他测试目录的 create_all。
    from lms_identity.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    engine = getattr(app.state, "engine", None)
    if engine is not None:
        await engine.dispose()
    app.state.engine = None
    app.state.session_factory = None


@pytest.fixture
async def platform_token(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> str:
    async with session_factory() as s:
        await s.execute(
            text(
                'INSERT INTO identity."platform_admin" '
                "(id, email, password_hash, name) "
                "VALUES (:id, :email, :hash, :name)"
            ),
            {
                "id": uuid4(),
                "email": PLATFORM_ADMIN_EMAIL,
                "hash": hash_password(ACME_PASSWORD),
                "name": "Root",
            },
        )
        await s.commit()
    r = await client.post(
        "/api/v1/platform/auth/login",
        json={"email": PLATFORM_ADMIN_EMAIL, "password": ACME_PASSWORD},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["access_token"])


@pytest.fixture
async def provisioned_tenant(
    client: AsyncClient, platform_token: str
) -> dict[str, Any]:
    r = await client.post(
        "/api/v1/platform/tenants",
        headers={"Authorization": f"Bearer {platform_token}"},
        json=ACME_BODY,
    )
    assert r.status_code == 201, r.text
    data: dict[str, Any] = r.json()
    return data


@pytest.fixture
async def tenant_admin_token(
    client: AsyncClient, provisioned_tenant: dict[str, Any]
) -> str:
    r = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "boss@acme.test",
            "password": ACME_PASSWORD,
            "tenant_slug": "acme",
        },
    )
    assert r.status_code == 200, r.text
    return str(r.json()["access_token"])


@pytest.fixture
async def admin_token(tenant_admin_token: str) -> str:
    """租户管理员令牌（与 tenant_admin_token 等价）。"""
    return tenant_admin_token


@pytest.fixture
async def member_token(client: AsyncClient, admin_token: str) -> str:
    """创建普通成员并登录，返回其访问令牌（无任何角色权限）。"""
    r = await client.post(
        "/api/v1/members",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "email": "staff@acme.test",
            "name": "Staff",
            "password": ACME_PASSWORD,
        },
    )
    assert r.status_code == 201, r.text
    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "staff@acme.test",
            "password": ACME_PASSWORD,
            "tenant_slug": "acme",
        },
    )
    assert login.status_code == 200, login.text
    return str(login.json()["access_token"])
