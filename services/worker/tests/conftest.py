from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator

import pytest
from lms_worker.consumer import EventConsumer, WorkerBase
from lms_worker.handlers import HANDLERS
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg.get_connection_url().replace("postgresql+psycopg2", "postgresql+asyncpg")


@pytest.fixture(scope="session")
def worker_db(pg_url: str) -> Iterator[str]:
    """创建 worker schema 与 worker 表。"""

    async def _create_schema() -> None:
        engine = create_async_engine(pg_url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("CREATE SCHEMA IF NOT EXISTS worker"))
                await conn.run_sync(WorkerBase.metadata.create_all)
        finally:
            await engine.dispose()

    asyncio.run(_create_schema())
    yield pg_url


@pytest.fixture(scope="session")
def session_factory(worker_db: str) -> async_sessionmaker[AsyncSession]:
    # 每个测试使用独立事件循环，NullPool 避免跨 loop 复用 asyncpg 连接
    engine = create_async_engine(worker_db, poolclass=NullPool)
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def consumer(session_factory: async_sessionmaker[AsyncSession]) -> EventConsumer:
    return EventConsumer(session_factory)


@pytest.fixture(autouse=True)
async def _isolate_worker_tables(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[None]:
    """测试间清空 worker 表并还原 HANDLERS 注册表。"""
    original = dict(HANDLERS)
    async with session_factory() as s:
        await s.execute(
            text(
                "TRUNCATE worker.processed_event, worker.event_attempt, worker.dead_letter"
            )
        )
        await s.commit()
    yield
    HANDLERS.clear()
    HANDLERS.update(original)
