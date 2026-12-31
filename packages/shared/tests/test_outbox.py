from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from lms_shared.db import Base, create_engine, create_session_factory
from lms_shared.events import EventEnvelope, make_event
from lms_shared.outbox import OutboxRelay, add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@pytest.fixture
async def factory(pg_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(pg_url, enforce_rls_role=False)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS shared"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE shared.outbox"))
    yield create_session_factory(engine)
    await engine.dispose()


@pytest.mark.asyncio
async def test_add_event_and_relay_publishes(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    env = make_event(
        event_type="identity.tenant.registered",
        tenant_id=uuid4(),
        aggregate_type="Tenant",
        aggregate_id=uuid4(),
        payload={"slug": "acme"},
    )
    async with factory() as session:
        await add_event(session, env)
        await session.commit()

    published: list[EventEnvelope] = []

    async def publish(e: EventEnvelope) -> None:
        published.append(e)

    relay = OutboxRelay(factory, publish)
    assert await relay.run_once() == 1
    assert published[0].event_id == env.event_id
    assert await relay.run_once() == 0


@pytest.mark.asyncio
async def test_relay_failure_keeps_unpublished_and_counts_attempts(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    env = make_event(
        event_type="identity.tenant.registered",
        tenant_id=uuid4(),
        aggregate_type="Tenant",
        aggregate_id=uuid4(),
        payload={},
    )
    async with factory() as session:
        await add_event(session, env)
        await session.commit()

    async def publish(e: EventEnvelope) -> None:
        raise RuntimeError("broker down")

    relay = OutboxRelay(factory, publish)
    assert await relay.run_once() == 0
    async with factory() as session:
        row = (
            await session.execute(text("SELECT attempts, published_at FROM shared.outbox"))
        ).one()
        assert row.attempts == 1
        assert row.published_at is None
