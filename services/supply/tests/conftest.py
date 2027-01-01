from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

import httpx
import jwt
import pytest
import respx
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

SUPPLY_DIR = Path(__file__).resolve().parents[1]
SHARED_DIR = Path(__file__).resolve().parents[3] / "packages" / "shared"
APP_DB_USER = "app_user"
APP_DB_PASSWORD = "supply_app_password"

# 清理时按依赖逆序排列的全部 supply 业务表（共 21 张）
SUPPLY_TABLES_SQL = (
    "supply.tracking_event, supply.shipment_item, supply.shipment, supply.logistics_channel, "
    "supply.inventory_opening_import, supply.inventory_reconciliation_item, "
    "supply.inventory_reconciliation, supply.stock_count_line, supply.stock_count, "
    "supply.stock_transfer_line, supply.stock_transfer, supply.inventory_ledger, "
    "supply.inventory_balance, supply.purchase_return_line, supply.purchase_return, "
    "supply.approval_record, supply.purchase_order_line, supply.purchase_order, "
    "supply.sourcing_offer, supply.warehouse, supply.supplier"
)


async def _create_app_role(admin_url: str) -> None:
    """创建受 RLS 约束的应用角色并授予 supply/shared schema 权限（账本仅可追加）。"""
    engine = create_async_engine(admin_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(f"CREATE ROLE {APP_DB_USER} LOGIN PASSWORD '{APP_DB_PASSWORD}'")
            )
            await conn.execute(text(f"GRANT USAGE ON SCHEMA supply TO {APP_DB_USER}"))
            await conn.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
                    f"IN SCHEMA supply TO {APP_DB_USER}"
                )
            )
            # 与迁移一致：inventory_ledger 为 append-only 账本，禁止修改与删除
            await conn.execute(
                text(f"REVOKE UPDATE, DELETE ON supply.inventory_ledger FROM {APP_DB_USER}")
            )
            # outbox 位于 shared schema，应用角色需要读写与清理权限
            await conn.execute(text(f"GRANT USAGE ON SCHEMA shared TO {APP_DB_USER}"))
            await conn.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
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
    """设置最小环境变量并把 shared + supply 迁移升级到 head，再改用受限角色连接。"""
    env = {
        "DATABASE_URL": pg_url,
        "REDIS_URL": "redis://localhost:6379/0",
        "RABBITMQ_URL": "amqp://guest:guest@localhost:5672/",
        "JWT_SECRET": "product-test-jwt-secret-0123456789abcdef",
        "INTERNAL_API_TOKEN": "test-internal-token",
        "PRODUCT_URL": "http://product.test",
    }
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        # 用子进程执行迁移：避免 alembic env / fileConfig 污染本进程的 metadata 与日志配置。
        # supply 事件写入 shared.outbox，先升级共享 schema 迁移。
        for ini_dir in (SHARED_DIR, SUPPLY_DIR):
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
async def _truncate_supply_tables(pg_url: str) -> None:
    """每个测试前用超级用户清空 supply 全部业务表与 shared.outbox。

    应用角色对 inventory_ledger 只有查询/追加权限（无 TRUNCATE/DELETE），清理须走管理员连接。
    """
    engine = create_async_engine(pg_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {SUPPLY_TABLES_SQL}, shared.outbox CASCADE"))
    finally:
        await engine.dispose()


@pytest.fixture
async def client(migrated_db: str) -> AsyncIterator[AsyncClient]:
    # 延迟导入：避免在 collection 阶段把 supply 模型注册进共享 Base.metadata
    from lms_supply.main import app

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
        permissions: tuple[str, ...] = ("supply:read", "supply:write", "supply:approve"),
    ) -> dict[str, str]:
        token = _encode_access_token(tenant_id=tenant_id, permissions=permissions)
        return {"Authorization": f"Bearer {token}"}

    return _factory


class SkuResolveMock:
    """product 内部 SKU 解析接口的 mock 状态：测试可登记预设映射与缺失集合。"""

    def __init__(self) -> None:
        self.code_map: dict[str, UUID | str] = {}
        self.missing_codes: set[str] = set()
        self.missing_ids: set[str] = set()
        self.calls: int = 0
        self.batch_sizes: list[int] = []


@pytest.fixture
def mock_sku_resolve(migrated_db: str) -> Iterator[SkuResolveMock]:
    """拦截 supply → product 的 POST /internal/skus/resolve。

    默认行为：codes 映射为 uuid5(NAMESPACE_DNS, f"{tenant_id}:{code}")（可用 code_map 覆盖），
    ids 视为全部存在；把 code / id 加入 missing_codes / missing_ids 即返回为缺失。
    """
    state = SkuResolveMock()

    def _handler(request: httpx.Request) -> httpx.Response:
        state.calls += 1
        body = json.loads(request.content or b"{}")
        tenant_id = request.headers.get("X-Tenant-Id", "")
        codes = body.get("codes") or []
        ids = body.get("ids") or []
        state.batch_sizes.append(len(codes) + len(ids))
        # 模拟 product SkuResolveRequest 单次最多 500 个 SKU 的上限
        if len(codes) > 500 or len(ids) > 500:
            return httpx.Response(
                422,
                json={"code": "VALIDATION_ERROR", "message": "单次最多解析 500 个 SKU"},
            )
        items: list[dict[str, str]] = []
        missing_codes: list[str] = []
        missing_ids: list[str] = []
        for code in codes:
            if code in state.missing_codes:
                missing_codes.append(code)
                continue
            preset = state.code_map.get(code)
            sku_id = (
                str(preset)
                if preset is not None
                else str(uuid5(NAMESPACE_DNS, f"{tenant_id}:{code}"))
            )
            items.append({"id": sku_id, "code": code, "status": "active"})
        for item_id in ids:
            if str(item_id) in state.missing_ids:
                missing_ids.append(str(item_id))
                continue
            items.append({"id": str(item_id), "code": f"SKU-{item_id}", "status": "active"})
        return httpx.Response(
            200,
            json={"items": items, "missing_codes": missing_codes, "missing_ids": missing_ids},
        )

    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://product.test/internal/skus/resolve").mock(side_effect=_handler)
        yield state
