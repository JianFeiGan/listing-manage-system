import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

IDENTITY_DIR = Path(__file__).resolve().parents[1]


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
        "JWT_SECRET": "jwt-test-key",
    }
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        config = Config(str(IDENTITY_DIR / "alembic.ini"))
        config.set_main_option("script_location", str(IDENTITY_DIR / "alembic"))
        command.upgrade(config, "head")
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
