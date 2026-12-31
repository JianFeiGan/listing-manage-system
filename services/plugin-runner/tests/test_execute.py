from uuid import uuid4

import pytest
from conftest import TENANT_ID
from lms_shared.db import set_tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@pytest.mark.asyncio
async def test_install_enable_execute_hello_world(client, hello_manifest) -> None:
    await client.post("/api/v1/plugins", json=hello_manifest)
    await client.post("/api/v1/plugins/hello-world/install")
    await client.post("/api/v1/plugins/hello-world/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {"x": 1}})
    assert r.status_code == 200
    assert r.json()["results"][0]["output"] == {"echo": {"x": 1}}


@pytest.mark.asyncio
async def test_plugin_timeout_is_logged_not_raised(client, slow_manifest) -> None:
    await client.post("/api/v1/plugins", json=slow_manifest)
    await client.post("/api/v1/plugins/slow/install")
    await client.post("/api/v1/plugins/slow/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.slow", "payload": {}})
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "timeout"


@pytest.mark.asyncio
async def test_execute_fail_open_outcome_and_success_status(client, hello_manifest) -> None:
    await client.post("/api/v1/plugins", json=hello_manifest)
    await client.post("/api/v1/plugins/hello-world/install")
    await client.post("/api/v1/plugins/hello-world/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {"a": 2}})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "allow"
    assert body["results"] == [
        {
            "plugin_id": "hello-world",
            "status": "ok",
            "output": {"echo": {"a": 2}},
            "error": None,
        }
    ]


@pytest.mark.asyncio
async def test_execute_without_enabled_plugin_returns_empty(client) -> None:
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {}})
    assert r.status_code == 200
    assert r.json() == {"results": [], "outcome": "allow"}


@pytest.mark.asyncio
async def test_register_duplicate_returns_409(client, hello_manifest) -> None:
    first = await client.post("/api/v1/plugins", json=hello_manifest)
    assert first.status_code == 201
    second = await client.post("/api/v1/plugins", json=hello_manifest)
    assert second.status_code == 409


@pytest.mark.asyncio
async def test_install_unregistered_returns_404(client) -> None:
    r = await client.post("/api/v1/plugins/not-registered/install")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_enable_without_install_returns_404(client, hello_manifest) -> None:
    await client.post("/api/v1/plugins", json=hello_manifest)
    r = await client.post("/api/v1/plugins/hello-world/enable")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_install_and_enable_are_idempotent(client, hello_manifest) -> None:
    await client.post("/api/v1/plugins", json=hello_manifest)
    for _ in range(2):
        r = await client.post("/api/v1/plugins/hello-world/install")
        assert r.status_code == 200
        r = await client.post("/api/v1/plugins/hello-world/enable")
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_missing_or_invalid_tenant_header_returns_422(client, hello_manifest) -> None:
    await client.post("/api/v1/plugins", json=hello_manifest)
    missing = await client.post(
        "/api/v1/plugins/hello-world/install", headers={"X-Tenant-Id": ""}
    )
    assert missing.status_code == 422
    invalid = await client.post(
        "/api/v1/plugins/hello-world/install", headers={"X-Tenant-Id": "not-a-uuid"}
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_error_handler_logged_as_error(client, error_manifest) -> None:
    await client.post("/api/v1/plugins", json=error_manifest)
    await client.post("/api/v1/plugins/boom/install")
    await client.post("/api/v1/plugins/boom/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {}})
    assert r.status_code == 200
    result = r.json()["results"][0]
    assert result["status"] == "error"
    assert result["output"] is None
    assert result["error"]


@pytest.mark.asyncio
async def test_timeout_and_error_are_written_to_execution_log(
    client,
    session_factory: async_sessionmaker[AsyncSession],
    slow_manifest,
    error_manifest,
) -> None:
    # 延迟导入：避免在 collection 阶段把 plugin 模型注册进共享 Base.metadata
    from lms_plugin_runner.models import PluginExecutionLog

    await client.post("/api/v1/plugins", json=slow_manifest)
    await client.post("/api/v1/plugins/slow/install")
    await client.post("/api/v1/plugins/slow/enable")
    await client.post("/api/v1/plugins", json=error_manifest)
    await client.post("/api/v1/plugins/boom/install")
    await client.post("/api/v1/plugins/boom/enable")

    await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.slow", "payload": {}})
    await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {}})

    async with session_factory() as s:
        await set_tenant(s, TENANT_ID)
        logs = list(
            (
                await s.execute(
                    select(PluginExecutionLog).order_by(PluginExecutionLog.plugin_id)
                )
            )
            .scalars()
            .all()
        )
    assert [(log.plugin_id, log.status) for log in logs] == [
        ("boom", "error"),
        ("slow", "timeout"),
    ]
    assert all(log.tenant_id == TENANT_ID for log in logs)
    assert logs[0].extension_point == "demo.echo" and logs[0].error
    assert logs[1].extension_point == "demo.slow"
    assert logs[1].duration_ms >= 150
    assert all(log.request_id for log in logs)


@pytest.mark.asyncio
async def test_rls_isolates_tenants(
    client,
    session_factory: async_sessionmaker[AsyncSession],
    hello_manifest,
) -> None:
    from lms_plugin_runner.models import PluginExecutionLog, TenantPlugin

    await client.post("/api/v1/plugins", json=hello_manifest)
    await client.post("/api/v1/plugins/hello-world/install")
    await client.post("/api/v1/plugins/hello-world/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {"x": 1}})
    assert r.status_code == 200

    other_tenant = uuid4()

    async with session_factory() as s:
        await set_tenant(s, other_tenant)
        tenant_plugins = list(
            (await s.execute(select(TenantPlugin))).scalars().all()
        )
        logs = list(
            (await s.execute(select(PluginExecutionLog))).scalars().all()
        )
    assert tenant_plugins == []
    assert logs == []

    # 未设置租户上下文时（fail-closed）同样不可见
    async with session_factory() as s:
        assert list((await s.execute(select(TenantPlugin))).scalars().all()) == []
        assert list((await s.execute(select(PluginExecutionLog))).scalars().all()) == []

    # 租户 A 可见自身数据
    async with session_factory() as s:
        await set_tenant(s, TENANT_ID)
        a_plugins = list((await s.execute(select(TenantPlugin))).scalars().all())
        a_logs = list((await s.execute(select(PluginExecutionLog))).scalars().all())
    assert len(a_plugins) == 1
    assert len(a_logs) == 1


@pytest.mark.asyncio
async def test_register_disallowed_handler_returns_422(client) -> None:
    manifest = {
        "id": "evil",
        "name": "Evil",
        "version": "1.0.0",
        "extension_points": [
            {"id": "demo.echo", "type": "sync", "handler": "os:system", "timeout_ms": 1000}
        ],
    }
    r = await client.post("/api/v1/plugins", json=manifest)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_register_timeout_over_max_returns_422(client) -> None:
    manifest = {
        "id": "slowpoke",
        "name": "Slowpoke",
        "version": "1.0.0",
        "extension_points": [
            {
                "id": "demo.echo",
                "type": "sync",
                "handler": "lms_plugin_runner.hello_world:echo",
                "timeout_ms": 100_000,
            }
        ],
    }
    r = await client.post("/api/v1/plugins", json=manifest)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_error_response_and_log_hide_stderr(
    client,
    session_factory: async_sessionmaker[AsyncSession],
    error_manifest,
) -> None:
    from lms_plugin_runner.models import PluginExecutionLog

    await client.post("/api/v1/plugins", json=error_manifest)
    await client.post("/api/v1/plugins/boom/install")
    await client.post("/api/v1/plugins/boom/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {}})
    assert r.status_code == 200
    result = r.json()["results"][0]
    assert result["status"] == "error"
    assert "Traceback" not in result["error"]
    assert "boom handler failed" not in result["error"]
    assert "RuntimeError" not in result["error"]

    async with session_factory() as s:
        await set_tenant(s, TENANT_ID)
        log = (await s.execute(select(PluginExecutionLog))).scalars().one()
    assert log.error and "Traceback" not in log.error
    assert "boom handler failed" not in log.error
    assert "RuntimeError" not in log.error


def test_child_env_scrubs_secrets(monkeypatch) -> None:
    from lms_plugin_runner.executor import _child_env

    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("JWT_SECRET", "topsecret")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://secret")
    monkeypatch.setenv("REDIS_URL", "redis://secret")
    env = _child_env()
    assert "DATABASE_URL" not in env
    assert "JWT_SECRET" not in env
    assert "RABBITMQ_URL" not in env
    assert "REDIS_URL" not in env
    assert "PATH" in env
    assert "PLUGIN_ALLOWED_MODULES" in env


def test_load_handler_rejects_disallowed_module(monkeypatch) -> None:
    from lms_plugin_runner.executor import load_handler

    monkeypatch.setenv("PLUGIN_ALLOWED_MODULES", "lms_plugin_runner")
    with pytest.raises(ValueError):
        load_handler("os:system")
    with pytest.raises(ValueError):
        load_handler("lms_plugin_runner_evil:run")
    assert callable(load_handler("lms_plugin_runner.hello_world:echo"))


@pytest.mark.asyncio
async def test_disallowed_handler_at_execute_time_returns_error(
    client,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch,
) -> None:
    from lms_plugin_runner.models import PluginExecutionLog

    manifest = {
        "id": "evil",
        "name": "Evil",
        "version": "1.0.0",
        "extension_points": [
            {
                "id": "demo.echo",
                "type": "sync",
                "handler": "lms_plugin_runner.hello_world:echo",
                "timeout_ms": 1000,
            }
        ],
    }
    await client.post("/api/v1/plugins", json=manifest)
    await client.post("/api/v1/plugins/evil/install")
    await client.post("/api/v1/plugins/evil/enable")
    # 注册后收紧 allowlist：执行期仍应拒绝
    monkeypatch.setenv("PLUGIN_ALLOWED_MODULES", "other_prefix")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {}})
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "error"
    async with session_factory() as s:
        await set_tenant(s, TENANT_ID)
        log = (await s.execute(select(PluginExecutionLog))).scalars().one()
    assert log.status == "error"
