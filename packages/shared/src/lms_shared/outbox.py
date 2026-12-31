from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Integer, String, Uuid, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from lms_shared.db import Base
from lms_shared.events import EventEnvelope

Publish = Callable[[EventEnvelope], Awaitable[None]]


class OutboxMessage(Base):
    """Outbox 表：与业务变更同事务写入，由 relay 异步投递。"""

    __tablename__ = "outbox"
    __table_args__ = {"schema": "shared"}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    event_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    event_type: Mapped[str] = mapped_column(String)
    event_version: Mapped[int] = mapped_column(Integer)
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    aggregate_type: Mapped[str] = mapped_column(String)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    trace_id: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)


async def add_event(session: AsyncSession, envelope: EventEnvelope) -> None:
    """在当前事务中追加一条待投递事件。"""
    session.add(
        OutboxMessage(
            id=uuid4(),
            event_id=envelope.event_id,
            event_type=envelope.event_type,
            event_version=envelope.event_version,
            tenant_id=envelope.tenant_id,
            aggregate_type=envelope.aggregate_type,
            aggregate_id=envelope.aggregate_id,
            occurred_at=envelope.occurred_at,
            trace_id=envelope.trace_id,
            payload=envelope.payload,
            attempts=0,
        )
    )


def _to_envelope(msg: OutboxMessage) -> EventEnvelope:
    return EventEnvelope(
        event_id=msg.event_id,
        event_type=msg.event_type,
        event_version=msg.event_version,
        tenant_id=msg.tenant_id,
        aggregate_type=msg.aggregate_type,
        aggregate_id=msg.aggregate_id,
        occurred_at=msg.occurred_at,
        trace_id=msg.trace_id,
        payload=msg.payload,
    )


class OutboxRelay:
    """轮询 outbox 并投递事件。失败时保留记录并累加 attempts。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        publish: Publish,
        batch_size: int = 100,
    ) -> None:
        self._session_factory = session_factory
        self._publish = publish
        self._batch_size = batch_size

    async def run_once(self) -> int:
        published_count = 0
        async with self._session_factory() as session:
            async with session.begin():
                rows = (
                    await session.execute(
                        select(OutboxMessage)
                        .where(OutboxMessage.published_at.is_(None))
                        .order_by(OutboxMessage.occurred_at)
                        .limit(self._batch_size)
                        .with_for_update(skip_locked=True)
                    )
                ).scalars().all()
                for msg in rows:
                    try:
                        await self._publish(_to_envelope(msg))
                    except Exception:
                        msg.attempts += 1
                    else:
                        msg.published_at = datetime.now(UTC)
                        published_count += 1
        return published_count
