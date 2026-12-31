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
