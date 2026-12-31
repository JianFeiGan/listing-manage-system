from __future__ import annotations

import asyncio
from functools import partial

import aio_pika
from lms_shared.events import EventEnvelope
from lms_shared.logging import get_logger
from lms_shared.outbox import OutboxRelay
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = get_logger(__name__)

EVENTS_EXCHANGE = "lms.events"


async def publish_to_rabbitmq(
    channel: aio_pika.abc.AbstractChannel, env: EventEnvelope
) -> None:
    """把事件投递到 lms.events topic exchange，routing key = event_type。"""
    exchange = await channel.declare_exchange(
        EVENTS_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
    )
    await exchange.publish(
        aio_pika.Message(
            body=env.model_dump_json().encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=str(env.event_id),
            type=env.event_type,
        ),
        routing_key=env.event_type,
    )


async def _sleep(interval: float, stop: asyncio.Event) -> None:
    """可被停止事件打断的等待。"""
    try:
        await asyncio.wait_for(stop.wait(), timeout=interval)
    except TimeoutError:
        pass


async def run_relay_forever(
    session_factory: async_sessionmaker[AsyncSession],
    rabbitmq_url: str,
    *,
    interval: float = 1.0,
    stop: asyncio.Event | None = None,
) -> None:
    """后台 relay：轮询 outbox 并投递 RabbitMQ；异常记录后重试，不拖垮 identity 进程。"""
    stop_event = stop if stop is not None else asyncio.Event()
    while not stop_event.is_set():
        try:
            connection = await aio_pika.connect_robust(rabbitmq_url)
        except Exception:
            logger.exception("outbox relay 连接 RabbitMQ 失败，稍后重试")
            await _sleep(interval, stop_event)
            continue
        async with connection:
            try:
                channel = await connection.channel()
            except Exception:
                logger.exception("outbox relay 创建 channel 失败，稍后重试")
                await _sleep(interval, stop_event)
                continue
            relay = OutboxRelay(
                session_factory,
                publish=partial(publish_to_rabbitmq, channel),
            )
            while not stop_event.is_set():
                try:
                    published = await relay.run_once()
                except Exception:
                    logger.exception("outbox relay 轮询失败，稍后重试")
                else:
                    if published:
                        logger.info("outbox relay 已投递 %s 条事件", published)
                await _sleep(interval, stop_event)
