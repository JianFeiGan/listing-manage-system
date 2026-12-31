from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class EventEnvelope(BaseModel):
    """跨服务事件信封。"""

    event_id: UUID
    event_type: str
    event_version: int = 1
    tenant_id: UUID
    aggregate_type: str
    aggregate_id: UUID
    occurred_at: datetime
    trace_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


def make_event(
    *,
    event_type: str,
    tenant_id: UUID,
    aggregate_type: str,
    aggregate_id: UUID,
    payload: dict[str, Any] | None = None,
    event_version: int = 1,
    trace_id: str | None = None,
) -> EventEnvelope:
    """生成带默认 event_id 与 occurred_at 的事件信封。"""
    return EventEnvelope(
        event_id=uuid4(),
        event_type=event_type,
        event_version=event_version,
        tenant_id=tenant_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        occurred_at=datetime.now(UTC),
        trace_id=trace_id,
        payload=payload if payload is not None else {},
    )
