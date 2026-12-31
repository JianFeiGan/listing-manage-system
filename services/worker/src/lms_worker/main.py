from __future__ import annotations

import asyncio

from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from lms_shared.logging import configure_logging

from lms_worker.consumer import EventConsumer


async def main() -> None:
    configure_logging("worker")
    settings = BaseServiceSettings()  # type: ignore[call-arg]
    # worker schema 表（processed_event/event_attempt/dead_letter）是跨租户运营表，
    # 无 tenant_id 业务语义、不启用租户 RLS（spec §3.5 的租户策略只针对带 tenant_id 的业务表）；
    # 运行连接使用受 create_engine 默认角色校验约束的受限角色 app_user
    engine = create_engine(settings.database_url)
    consumer = EventConsumer(create_session_factory(engine))
    try:
        await consumer.consume_forever(settings.rabbitmq_url)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
