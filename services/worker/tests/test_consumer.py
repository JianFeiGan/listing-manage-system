from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import aio_pika
import pytest
from lms_shared.events import make_event
from lms_worker.consumer import (
    DEAD_EXCHANGE,
    DEAD_QUEUE,
    EVENTS_EXCHANGE,
    RETRY_EXCHANGE,
    RETRY_QUEUE,
    WORKER_QUEUE,
    EventConsumer,
    RabbitMQPublisher,
    WorkerBase,
)
from lms_worker.handlers import HANDLERS, handle_demo_ping, handle_tenant_registered
from sqlalchemy import text


@pytest.mark.asyncio
async def test_same_event_id_handled_once(consumer, session_factory) -> None:
    calls = []

    async def handler(env):
        calls.append(env.event_id)

    HANDLERS["demo.ping"] = handler
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    await consumer.handle(env)
    await consumer.handle(env)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_failing_handler_moves_to_dead_after_max_attempts(consumer) -> None:
    async def boom(env):
        raise RuntimeError("boom")

    HANDLERS["demo.boom"] = boom
    env = make_event(event_type="demo.boom", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    for _ in range(5):
        await consumer.handle(env)
    assert await consumer.is_dead(env.event_id)


@pytest.mark.asyncio
async def test_live_event_is_not_dead(consumer) -> None:
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    await consumer.handle(env)
    assert not await consumer.is_dead(env.event_id)


@pytest.mark.asyncio
async def test_failure_publishes_retry_then_dead(session_factory) -> None:
    retries: list[float] = []
    deads: list[Any] = []

    async def record_retry(env, delay):
        retries.append(delay)

    async def record_dead(env):
        deads.append(env.event_id)

    consumer = EventConsumer(
        session_factory, retry_publisher=record_retry, dead_publisher=record_dead
    )

    async def boom(env):
        raise RuntimeError("boom")

    HANDLERS["demo.boom"] = boom
    env = make_event(event_type="demo.boom", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    for _ in range(5):
        await consumer.handle(env)
    assert retries == [1.0, 2.0, 4.0, 8.0]
    assert deads == [env.event_id]
    # 进死信后的重复投递直接跳过
    await consumer.handle(env)
    assert len(deads) == 1


@pytest.mark.asyncio
async def test_unknown_event_type_goes_to_dead(consumer) -> None:
    env = make_event(event_type="unknown.type", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    for _ in range(5):
        await consumer.handle(env)
    assert await consumer.is_dead(env.event_id)


@pytest.mark.asyncio
async def test_builtin_handlers_run(consumer) -> None:
    for event_type in ("identity.tenant.registered", "demo.ping"):
        env = make_event(event_type=event_type, tenant_id=uuid4(), aggregate_type="Demo",
                         aggregate_id=uuid4(), payload={"k": "v"})
        await consumer.handle(env)


@pytest.mark.asyncio
async def test_hello_world_handlers_directly() -> None:
    env = make_event(event_type="identity.tenant.registered", tenant_id=uuid4(),
                     aggregate_type="Demo", aggregate_id=uuid4(), payload={"k": "v"})
    await handle_tenant_registered(env)
    await handle_demo_ping(env)


class _FakeQueue:
    def __init__(self, name: str, arguments: dict[str, Any] | None = None) -> None:
        self.name = name
        self.arguments = arguments or {}
        self.bindings: list[tuple[Any, str]] = []

    async def bind(self, exchange: Any, routing_key: str) -> None:
        self.bindings.append((exchange, routing_key))


class _FakeExchange:
    def __init__(self, name: str) -> None:
        self.name = name
        self.published: list[tuple[Any, str]] = []

    async def publish(self, message: Any, routing_key: str) -> None:
        self.published.append((message, routing_key))


class _FakeChannel:
    def __init__(self) -> None:
        self.default_exchange = _FakeExchange("")
        self.exchanges: dict[str, _FakeExchange] = {}
        self.queues: dict[str, _FakeQueue] = {}
        self.declared_exchanges: list[tuple[str, Any, bool]] = []
        self.declared_queues: list[tuple[str, bool, dict[str, Any]]] = []

    async def get_exchange(self, name: str) -> _FakeExchange:
        return self.exchanges[name]

    async def declare_exchange(
        self, name: str, exchange_type: Any, *, durable: bool = False
    ) -> _FakeExchange:
        self.declared_exchanges.append((name, exchange_type, durable))
        exchange = _FakeExchange(name)
        self.exchanges[name] = exchange
        return exchange

    async def declare_queue(
        self, name: str, *, durable: bool = False, arguments: dict[str, Any] | None = None
    ) -> _FakeQueue:
        self.declared_queues.append((name, durable, arguments or {}))
        queue = _FakeQueue(name, arguments)
        self.queues[name] = queue
        return queue


@pytest.mark.asyncio
async def test_rabbitmq_publisher_retry_and_dead() -> None:
    channel = _FakeChannel()
    publisher = RabbitMQPublisher(channel)  # type: ignore[arg-type]
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})

    await publisher.publish_retry(env, 4)
    # publish_retry 自行声明 retry exchange（幂等），不依赖外部先声明
    assert (RETRY_EXCHANGE, aio_pika.ExchangeType.TOPIC, True) in channel.declared_exchanges
    retry_msg, retry_key = channel.exchanges[RETRY_EXCHANGE].published[0]
    assert retry_key == env.event_type
    assert retry_msg.expiration == 4000

    await publisher.publish_dead(env)
    # 死信走 lms.events.dlx topic exchange，routing key = event_type
    assert (DEAD_EXCHANGE, aio_pika.ExchangeType.TOPIC, True) in channel.declared_exchanges
    dead_msg, dead_key = channel.exchanges[DEAD_EXCHANGE].published[0]
    assert dead_key == env.event_type
    assert dead_msg.expiration is None
    assert channel.default_exchange.published == []


@pytest.mark.asyncio
async def test_declare_topology() -> None:
    channel = _FakeChannel()
    await EventConsumer._declare_topology(channel)  # type: ignore[arg-type]
    assert set(channel.exchanges) == {EVENTS_EXCHANGE, RETRY_EXCHANGE, DEAD_EXCHANGE}
    assert set(channel.queues) == {WORKER_QUEUE, RETRY_QUEUE, DEAD_QUEUE}
    assert {(name, durable) for name, _type, durable in channel.declared_exchanges} == {
        (EVENTS_EXCHANGE, True),
        (RETRY_EXCHANGE, True),
        (DEAD_EXCHANGE, True),
    }
    assert {name for name, _durable, _args in channel.declared_queues} == {
        WORKER_QUEUE,
        RETRY_QUEUE,
        DEAD_QUEUE,
    }
    assert channel.queues[RETRY_QUEUE].arguments == {"x-dead-letter-exchange": EVENTS_EXCHANGE}
    assert channel.queues[WORKER_QUEUE].arguments == {"x-dead-letter-exchange": DEAD_EXCHANGE}

    worker_binding = channel.queues[WORKER_QUEUE].bindings[0]
    assert worker_binding[0].name == EVENTS_EXCHANGE
    assert worker_binding[1] == "#"
    retry_binding = channel.queues[RETRY_QUEUE].bindings[0]
    assert retry_binding[0].name == RETRY_EXCHANGE
    assert retry_binding[1] == "#"
    dead_binding = channel.queues[DEAD_QUEUE].bindings[0]
    assert dead_binding[0].name == DEAD_EXCHANGE
    assert dead_binding[1] == "#"


async def test_migration_creates_worker_tables(session_factory) -> None:
    async with session_factory() as s:
        tables = (
            await s.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'worker'"
                )
            )
        ).scalars().all()
    assert {"processed_event", "event_attempt", "dead_letter"} <= set(tables)


def test_worker_tables_isolated_in_schema() -> None:
    assert {t.schema for t in WorkerBase.metadata.tables.values()} == {"worker"}


class _FakeIncomingMessage:
    """模拟 aio_pika IncomingMessage 的 ack/nack/reject 行为。"""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.acked = False
        self.nacked: list[bool] = []
        self.rejected: list[bool] = []

    @asynccontextmanager
    async def process(self, *, requeue: bool = True):
        try:
            yield
        except Exception:
            self.nacked.append(requeue)
            raise
        else:
            self.acked = True

    async def reject(self, *, requeue: bool = True) -> None:
        self.rejected.append(requeue)


@pytest.mark.asyncio
async def test_on_message_rejects_poison_payload_without_requeue(consumer) -> None:
    message = _FakeIncomingMessage(b"not-json")
    await consumer._on_message(message)  # type: ignore[arg-type]
    assert message.rejected == [False]
    assert message.acked is False
    assert message.nacked == []


@pytest.mark.asyncio
async def test_on_message_nacks_without_requeue_when_session_factory_fails() -> None:
    def broken_factory():
        raise RuntimeError("database down")

    consumer = EventConsumer(broken_factory)  # type: ignore[arg-type]
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    message = _FakeIncomingMessage(env.model_dump_json().encode())
    with pytest.raises(RuntimeError, match="database down"):
        await consumer._on_message(message)  # type: ignore[arg-type]
    assert message.nacked == [False]
    assert message.acked is False
    assert message.rejected == []


@pytest.mark.asyncio
async def test_on_message_nacks_without_requeue_when_retry_publish_fails(
    session_factory,
) -> None:
    async def boom(env):
        raise RuntimeError("handler failed")

    async def broken_retry(env, delay):
        raise RuntimeError("broker down")

    HANDLERS["demo.ping"] = boom
    consumer = EventConsumer(session_factory, retry_publisher=broken_retry)
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    message = _FakeIncomingMessage(env.model_dump_json().encode())
    with pytest.raises(RuntimeError, match="broker down"):
        await consumer._on_message(message)  # type: ignore[arg-type]
    assert message.nacked == [False]
    assert message.acked is False
    assert message.rejected == []


@pytest.mark.asyncio
async def test_on_message_acks_after_successful_handle(consumer) -> None:
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    message = _FakeIncomingMessage(env.model_dump_json().encode())
    await consumer._on_message(message)  # type: ignore[arg-type]
    assert message.acked is True
    assert message.nacked == []
    assert message.rejected == []
