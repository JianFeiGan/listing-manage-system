from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import aio_pika
from lms_shared.events import EventEnvelope
from lms_shared.logging import get_logger
from pydantic import ValidationError
from sqlalchemy import DateTime, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from lms_worker.handlers import HANDLERS
from lms_worker.retry import MAX_ATTEMPTS, next_delay

logger = get_logger(__name__)

SCHEMA = "worker"
EVENTS_EXCHANGE = "lms.events"
WORKER_QUEUE = "lms.events.worker"
RETRY_EXCHANGE = "lms.events.retry"
RETRY_QUEUE = "lms.events.worker.retry"
DEAD_EXCHANGE = "lms.events.dlx"
DEAD_QUEUE = "lms.events.dead"

RetryPublisher = Callable[[EventEnvelope, float], Awaitable[None]]
DeadPublisher = Callable[[EventEnvelope], Awaitable[None]]


class WorkerBase(DeclarativeBase):
    """worker schema 内表的公共基类（与其他服务元数据隔离）。"""


class ProcessedEvent(WorkerBase):
    """已处理事件（幂等去重）。"""

    __tablename__ = "processed_event"
    __table_args__ = {"schema": SCHEMA}

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    event_type: Mapped[str] = mapped_column(String)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EventAttempt(WorkerBase):
    """事件处理失败次数。"""

    __tablename__ = "event_attempt"
    __table_args__ = {"schema": SCHEMA}

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DeadLetter(WorkerBase):
    """死信记录。"""

    __tablename__ = "dead_letter"
    __table_args__ = {"schema": SCHEMA}

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    event_type: Mapped[str] = mapped_column(String)
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    attempts: Mapped[int] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RabbitMQPublisher:
    """把重试/死信消息发布到 RabbitMQ。"""

    def __init__(self, channel: aio_pika.abc.AbstractChannel) -> None:
        self._channel = channel

    @staticmethod
    def _build_message(
        env: EventEnvelope, *, expiration_ms: int | None = None
    ) -> aio_pika.Message:
        return aio_pika.Message(
            body=env.model_dump_json().encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=str(env.event_id),
            type=env.event_type,
            expiration=expiration_ms,
        )

    async def publish_retry(self, env: EventEnvelope, delay: float) -> None:
        """投递到重试队列，过期后经 DLX 回到 lms.events 重新分发。

        routing key = event_type（发布侧约定）；exchange 声明幂等，不依赖外部先声明。
        """
        exchange = await self._channel.declare_exchange(
            RETRY_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        await exchange.publish(
            self._build_message(env, expiration_ms=int(delay * 1000)),
            routing_key=env.event_type,
        )

    async def publish_dead(self, env: EventEnvelope) -> None:
        """投递到死信 topic exchange（lms.events.dlx），routing key = event_type。

        死信队列 lms.events.dead 以 # 绑定该 exchange，保留按 event_type 路由/重放的语义。
        """
        exchange = await self._channel.declare_exchange(
            DEAD_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        await exchange.publish(self._build_message(env), routing_key=env.event_type)


class EventConsumer:
    """事件消费者：幂等处理 + 失败重试 + 死信。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        retry_publisher: RetryPublisher | None = None,
        dead_publisher: DeadPublisher | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._retry_publisher = retry_publisher
        self._dead_publisher = dead_publisher

    async def handle(self, env: EventEnvelope) -> None:
        """处理单条事件；同一 event_id 只成功处理一次。"""
        error: str | None = None
        async with self._session_factory() as session:
            if not await self._claim(session, env):
                await session.rollback()
                return
            try:
                handler = HANDLERS.get(env.event_type)
                if handler is None:
                    raise LookupError(f"未注册事件处理器: {env.event_type}")
                await handler(env)
            except Exception as exc:
                await session.rollback()
                error = f"{type(exc).__name__}: {exc}"
            else:
                await session.commit()
        if error is not None:
            await self._record_failure(env, error)

    async def is_dead(self, event_id: UUID) -> bool:
        async with self._session_factory() as session:
            return await session.get(DeadLetter, event_id) is not None

    @staticmethod
    async def _claim(session: AsyncSession, env: EventEnvelope) -> bool:
        """尝试写入 processed_event；已存在则说明重复投递。"""
        stmt = (
            pg_insert(ProcessedEvent)
            .values(
                event_id=env.event_id,
                event_type=env.event_type,
                processed_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=["event_id"])
            .returning(ProcessedEvent.event_id)
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def _record_failure(self, env: EventEnvelope, error: str) -> None:
        now = datetime.now(UTC)
        attempts = 0
        async with self._session_factory() as session:
            attempt_stmt = (
                pg_insert(EventAttempt)
                .values(
                    event_id=env.event_id,
                    attempts=1,
                    last_error=error,
                    updated_at=now,
                )
                .on_conflict_do_update(
                    index_elements=["event_id"],
                    set_={
                        "attempts": EventAttempt.attempts + 1,
                        "last_error": error,
                        "updated_at": now,
                    },
                )
                .returning(EventAttempt.attempts)
            )
            attempts = (await session.execute(attempt_stmt)).scalar_one()
            if attempts >= MAX_ATTEMPTS:
                await session.execute(
                    pg_insert(DeadLetter)
                    .values(
                        event_id=env.event_id,
                        event_type=env.event_type,
                        tenant_id=env.tenant_id,
                        payload=env.payload,
                        attempts=attempts,
                        last_error=error,
                        failed_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=["event_id"])
                )
                # 进死信后标记为已处理，避免重复投递再次执行
                await session.execute(
                    pg_insert(ProcessedEvent)
                    .values(
                        event_id=env.event_id,
                        event_type=env.event_type,
                        processed_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=["event_id"])
                )
            await session.commit()

        if attempts >= MAX_ATTEMPTS:
            logger.error(
                "事件进入死信 event_id=%s event_type=%s attempts=%s error=%s",
                env.event_id,
                env.event_type,
                attempts,
                error,
            )
            if self._dead_publisher is not None:
                await self._dead_publisher(env)
        else:
            delay = next_delay(attempts - 1)
            logger.warning(
                "事件处理失败，稍后重试 event_id=%s event_type=%s attempts=%s delay=%s error=%s",
                env.event_id,
                env.event_type,
                attempts,
                delay,
                error,
            )
            if self._retry_publisher is not None:
                await self._retry_publisher(env, delay)

    async def consume_forever(self, rabbitmq_url: str, *, prefetch_count: int = 10) -> None:
        """连接 RabbitMQ 并持续消费 lms.events.worker 队列。

        路由约定：发布侧以 event_type 作为 routing key；worker 单队列以 # 绑定
        lms.events 消费全部事件类型（未知类型由 handle 走重试/死信，失败显形）。
        """
        connection = await aio_pika.connect_robust(rabbitmq_url)
        async with connection:
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=prefetch_count)
            await self._declare_topology(channel)
            publisher = RabbitMQPublisher(channel)
            if self._retry_publisher is None:
                self._retry_publisher = publisher.publish_retry
            if self._dead_publisher is None:
                self._dead_publisher = publisher.publish_dead
            queue = await channel.get_queue(WORKER_QUEUE)
            await queue.consume(self._on_message)
            await asyncio.Event().wait()

    @staticmethod
    async def _declare_topology(channel: aio_pika.abc.AbstractChannel) -> None:
        """声明事件、重试、死信拓扑。

        路由约定：发布侧 routing key = event_type。
        - worker_queue 以 # 绑定 lms.events：单队列消费所有事件类型；未知 event_type
          由 handle 抛 LookupError 走重试/死信，不会静默丢弃。
        - worker_queue 配置 x-dead-letter-exchange=lms.events.dlx —— 基础设施异常或毒消息
          以 requeue=False 拒绝后经 DLX 进入 lms.events.dead 死信队列，不丢失、不无界热重排；
          业务处理失败仍由 handle 内部走重试/死信表 + publish_retry/publish_dead。
        - retry_queue 以 # 绑定专用 retry exchange：所有重试消息进同一延迟队列，
          per-message TTL 过期后经 x-dead-letter-exchange 回到 lms.events，
          原 routing key（event_type）保留并重新路由到 worker_queue。
        - dead_queue 以 # 绑定死信 topic exchange lms.events.dlx，保留按 event_type 路由。
        """
        events_exchange = await channel.declare_exchange(
            EVENTS_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        worker_queue = await channel.declare_queue(
            WORKER_QUEUE,
            durable=True,
            arguments={"x-dead-letter-exchange": DEAD_EXCHANGE},
        )
        await worker_queue.bind(events_exchange, routing_key="#")

        retry_exchange = await channel.declare_exchange(
            RETRY_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        retry_queue = await channel.declare_queue(
            RETRY_QUEUE,
            durable=True,
            arguments={"x-dead-letter-exchange": EVENTS_EXCHANGE},
        )
        await retry_queue.bind(retry_exchange, routing_key="#")

        dead_exchange = await channel.declare_exchange(
            DEAD_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        dead_queue = await channel.declare_queue(DEAD_QUEUE, durable=True)
        await dead_queue.bind(dead_exchange, routing_key="#")

    async def _on_message(self, message: aio_pika.abc.AbstractIncomingMessage) -> None:
        try:
            env = EventEnvelope.model_validate_json(message.body)
        except ValidationError:
            # 毒消息无法解析信封，重放也不会成功：记错误日志并拒绝（不重新入队）
            logger.error("丢弃无法解析的事件消息：非合法 EventEnvelope JSON")
            await message.reject(requeue=False)
            return
        # 不再 requeue=True 无界重排（避免 DB 故障时热循环 DoS）；
        # nack 后经 DLX 进死信队列可人工重放/排查。
        # handle 内部业务失败已记录到 event_attempt 并走重试/死信表，正常返回会被 ack；
        # 基础设施/发布异常抛出时 requeue=False 拒绝并进入 lms.events.dead。
        async with message.process(requeue=False):
            await self.handle(env)
