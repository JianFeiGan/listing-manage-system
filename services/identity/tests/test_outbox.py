from __future__ import annotations

import asyncio
import json
import os
from typing import Any
from uuid import UUID, uuid4

import aio_pika
import pytest
from httpx import AsyncClient
from lms_shared.db import create_engine
from lms_shared.events import EventEnvelope, make_event
from lms_shared.outbox import OutboxRelay
from lms_worker.handlers import HANDLERS
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

ACME_BODY: dict[str, Any] = {
    "tenant_name": "Acme",
    "tenant_slug": "acme",
    "admin_email": "boss@acme.test",
    "admin_password": "secret123",
    "admin_name": "Boss",
}


@pytest.mark.asyncio
async def test_create_tenant_writes_outbox_event(
    client: AsyncClient, platform_token: str, migrated_db: str
) -> None:
    r = await client.post(
        "/api/v1/platform/tenants",
        headers={"Authorization": f"Bearer {platform_token}"},
        json=ACME_BODY,
    )
    assert r.status_code == 201, r.text
    tenant_id = UUID(r.json()["tenant_id"])

    # 以受限角色 app_user 查询 shared.outbox，同时验证 schema/表授权
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT event_type, tenant_id, aggregate_type, aggregate_id, "
                        "trace_id, payload, published_at FROM shared.outbox"
                    )
                )
            ).all()
    finally:
        await engine.dispose()

    assert len(rows) == 1
    row = rows[0]
    assert row.event_type == "identity.tenant.registered"
    assert row.tenant_id == tenant_id
    assert row.aggregate_type == "tenant"
    assert row.aggregate_id == tenant_id
    payload = row.payload if isinstance(row.payload, dict) else json.loads(row.payload)
    assert payload == {"slug": "acme"}
    assert row.published_at is None
    # 请求上下文（observability 中间件）的 trace_id 透传到 outbox
    assert row.trace_id is not None
    UUID(hex=row.trace_id)


@pytest.mark.asyncio
async def test_outbox_relay_to_worker_hello_world(
    provisioned_tenant: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    envelopes: list[EventEnvelope] = []

    async def publish(env: EventEnvelope) -> None:
        envelopes.append(env)

    relay = OutboxRelay(session_factory, publish)
    assert await relay.run_once() == 1
    assert len(envelopes) == 1
    env = envelopes[0]
    assert env.event_type == "identity.tenant.registered"
    assert env.tenant_id == UUID(provisioned_tenant["tenant_id"])
    assert env.aggregate_type == "tenant"
    assert env.aggregate_id == env.tenant_id
    assert env.payload == {"slug": "acme"}

    # 进程内 hello-world 消费链：worker handler 可直接处理该事件
    await HANDLERS[env.event_type](env)

    async with session_factory() as s:
        row = (await s.execute(text("SELECT published_at FROM shared.outbox"))).one()
    assert row.published_at is not None


class _FakeExchange:
    def __init__(self, name: str) -> None:
        self.name = name
        self.published: list[tuple[aio_pika.Message, str]] = []

    async def publish(self, message: aio_pika.Message, routing_key: str) -> None:
        self.published.append((message, routing_key))


class _FakeChannel:
    def __init__(self) -> None:
        self.declared: list[tuple[str, Any, bool]] = []
        self.exchanges: dict[str, _FakeExchange] = {}

    async def declare_exchange(
        self, name: str, exchange_type: Any, *, durable: bool = False
    ) -> _FakeExchange:
        self.declared.append((name, exchange_type, durable))
        exchange = _FakeExchange(name)
        self.exchanges[name] = exchange
        return exchange


class _FakeConnection:
    def __init__(self, channel: _FakeChannel) -> None:
        self._channel = channel
        self.closed = False

    async def channel(self) -> _FakeChannel:
        return self._channel

    async def __aenter__(self) -> _FakeConnection:
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_publish_to_rabbitmq_uses_event_type_routing_key() -> None:
    from lms_identity.relay import publish_to_rabbitmq

    channel = _FakeChannel()
    env = make_event(
        event_type="identity.tenant.registered",
        tenant_id=uuid4(),
        aggregate_type="tenant",
        aggregate_id=uuid4(),
        payload={"slug": "acme"},
    )
    await publish_to_rabbitmq(channel, env)  # type: ignore[arg-type]

    assert channel.declared == [("lms.events", aio_pika.ExchangeType.TOPIC, True)]
    exchange = channel.exchanges["lms.events"]
    assert len(exchange.published) == 1
    message, routing_key = exchange.published[0]
    assert routing_key == env.event_type
    assert message.body == env.model_dump_json().encode()
    assert message.content_type == "application/json"
    assert message.message_id == str(env.event_id)
    assert message.type == env.event_type
    assert message.delivery_mode == aio_pika.DeliveryMode.PERSISTENT


@pytest.mark.asyncio
async def test_run_relay_forever_publishes_then_stops(
    provisioned_tenant: dict[str, Any],
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lms_identity import relay as relay_module
    from lms_identity.relay import run_relay_forever

    channel = _FakeChannel()
    connection = _FakeConnection(channel)

    async def fake_connect(url: str) -> _FakeConnection:
        assert url == "amqp://test/"
        return connection

    monkeypatch.setattr(relay_module.aio_pika, "connect_robust", fake_connect)
    stop = asyncio.Event()
    task = asyncio.create_task(
        run_relay_forever(session_factory, "amqp://test/", interval=0.01, stop=stop)
    )
    for _ in range(200):
        if channel.exchanges.get("lms.events") and channel.exchanges["lms.events"].published:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    assert connection.closed
    published = channel.exchanges["lms.events"].published
    assert len(published) == 1
    assert published[0][1] == "identity.tenant.registered"


@pytest.mark.asyncio
async def test_lifespan_tolerates_broker_down_and_disposes_engine(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lms_identity import relay as relay_module
    from lms_identity.main import app

    attempts: list[str] = []

    async def broken_connect(url: str) -> object:
        attempts.append(url)
        raise RuntimeError("broker down")

    monkeypatch.setattr(relay_module.aio_pika, "connect_robust", broken_connect)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.05)
    # 启动不阻塞、后台重试失败被记录；关闭后引擎释放
    assert attempts
    assert getattr(app.state, "engine", None) is None
    assert getattr(app.state, "session_factory", None) is None


def test_identity_relay_reexports_shared_relay() -> None:
    from lms_identity import relay as identity_relay
    from lms_shared import relay as shared_relay

    assert identity_relay.run_relay_forever is shared_relay.run_relay_forever
    assert identity_relay.publish_to_rabbitmq is shared_relay.publish_to_rabbitmq
    assert identity_relay.EVENTS_EXCHANGE == shared_relay.EVENTS_EXCHANGE
