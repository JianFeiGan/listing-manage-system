from __future__ import annotations

import asyncio

from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from lms_shared.logging import configure_logging

from lms_worker.consumer import EventConsumer


async def main() -> None:
    configure_logging("worker")
    settings = BaseServiceSettings()  # type: ignore[call-arg]
    # worker schema 内表不启用 RLS，使用服务自身连接角色
    engine = create_engine(settings.database_url, enforce_rls_role=False)
    consumer = EventConsumer(create_session_factory(engine))
    try:
        await consumer.consume_forever(settings.rabbitmq_url)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
