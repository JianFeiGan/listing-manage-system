from __future__ import annotations

from collections.abc import Awaitable, Callable

from lms_shared.events import EventEnvelope
from lms_shared.logging import get_logger

Handler = Callable[[EventEnvelope], Awaitable[None]]

logger = get_logger(__name__)


async def handle_tenant_registered(env: EventEnvelope) -> None:
    """hello-world：记录租户注册事件。"""
    logger.info(
        "收到租户注册事件 event_id=%s tenant_id=%s aggregate_id=%s",
        env.event_id,
        env.tenant_id,
        env.aggregate_id,
    )


async def handle_demo_ping(env: EventEnvelope) -> None:
    """hello-world：记录 demo.ping 事件。"""
    logger.info(
        "收到 demo.ping 事件 event_id=%s tenant_id=%s payload=%s",
        env.event_id,
        env.tenant_id,
        env.payload,
    )


HANDLERS: dict[str, Handler] = {
    "identity.tenant.registered": handle_tenant_registered,
    "demo.ping": handle_demo_ping,
}
