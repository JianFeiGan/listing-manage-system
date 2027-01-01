from __future__ import annotations

import aio_pika  # noqa: F401  # 既有测试通过 lms_identity.relay.aio_pika 打补丁
from lms_shared.relay import EVENTS_EXCHANGE, publish_to_rabbitmq, run_relay_forever

__all__ = ["EVENTS_EXCHANGE", "publish_to_rabbitmq", "run_relay_forever"]
