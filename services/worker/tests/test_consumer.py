from typing import Any
from uuid import uuid4

import pytest
from lms_shared.events import make_event
from lms_worker.consumer import (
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
    def __init__(self, name: str) -> None:
        self.name = name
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

    async def get_exchange(self, name: str) -> _FakeExchange:
        return self.exchanges[name]

    async def declare_exchange(self, name: str, *_args: Any, **_kwargs: Any) -> _FakeExchange:
        exchange = _FakeExchange(name)
        self.exchanges[name] = exchange
        return exchange

    async def declare_queue(
        self, name: str, *_args: Any, **_kwargs: Any
    ) -> _FakeQueue:
        queue = _FakeQueue(name)
        self.queues[name] = queue
        return queue


@pytest.mark.asyncio
async def test_rabbitmq_publisher_retry_and_dead() -> None:
    channel = _FakeChannel()
    channel.exchanges[RETRY_EXCHANGE] = _FakeExchange(RETRY_EXCHANGE)
    publisher = RabbitMQPublisher(channel)  # type: ignore[arg-type]
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})

    await publisher.publish_retry(env, 4)
    retry_msg, retry_key = channel.exchanges[RETRY_EXCHANGE].published[0]
    assert retry_key == "demo.ping"
    assert retry_msg.expiration == 4000

    await publisher.publish_dead(env)
    dead_msg, dead_key = channel.default_exchange.published[0]
    assert dead_key == DEAD_QUEUE
    assert dead_msg.expiration is None


@pytest.mark.asyncio
async def test_declare_topology() -> None:
    channel = _FakeChannel()
    await EventConsumer._declare_topology(channel)  # type: ignore[arg-type]
    assert set(channel.exchanges) == {EVENTS_EXCHANGE, RETRY_EXCHANGE}
    assert set(channel.queues) == {WORKER_QUEUE, RETRY_QUEUE, DEAD_QUEUE}
    worker_binding = channel.queues[WORKER_QUEUE].bindings[0]
    assert worker_binding[0].name == EVENTS_EXCHANGE
    assert worker_binding[1] == "#"
    retry_binding = channel.queues[RETRY_QUEUE].bindings[0]
    assert retry_binding[0].name == RETRY_EXCHANGE


def test_worker_tables_isolated_in_schema() -> None:
    assert {t.schema for t in WorkerBase.metadata.tables.values()} == {"worker"}
