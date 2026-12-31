"""插件注册、安装、启用与同步扩展点执行 API。

M0 信任边界（安全补偿控制，完整方案属 M7 插件体系完善）：
- plugin-runner 是内部 HTTP 服务：不经 nginx 暴露，compose 不对外发布端口。
- `/api/v1/plugins*` 依赖网关注入的 `X-Tenant-Id` 约定（网关负责剥离客户端伪造头）；
  M0 不做服务内鉴权/权限码校验（scope token、`plugin:manage` 权限码校验属 M7）。
- `/internal/execute` 仅允许内部服务调用；服务间鉴权（scope token）属 M7。
- handler 模块受 `PLUGIN_ALLOWED_MODULES` 白名单限制，子进程使用脱敏最小环境变量。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Request
from lms_plugin_sdk.manifest import PluginManifest
from lms_plugin_sdk.types import FAIL_OPEN_EXTENSION_POINTS
from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory, set_tenant
from lms_shared.errors import AppError, ConflictError, NotFoundError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State

from lms_plugin_runner.executor import execute_handler, validate_handler
from lms_plugin_runner.models import (
    Plugin,
    PluginExecutionLog,
    PluginVersion,
    TenantPlugin,
)

router = APIRouter(tags=["plugins"])

TenantIdHeader = Annotated[UUID, Header()]


class InvalidHandlerError(AppError):
    """插件清单中的 handler 格式非法或模块不在 allowlist。"""

    code = "INVALID_HANDLER"
    status_code = 422


class ExecuteRequest(BaseModel):
    """同步扩展点执行请求。"""

    tenant_id: UUID
    extension_point: str
    payload: dict[str, Any] = Field(default_factory=dict)


def _session_factory_for(state: State) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] | None = getattr(state, "session_factory", None)
    if factory is None:
        settings = BaseServiceSettings()  # type: ignore[call-arg]
        engine = create_engine(settings.database_url)
        state.engine = engine
        factory = create_session_factory(engine)
        state.session_factory = factory
    return factory


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = _session_factory_for(request.app.state)
    async with factory() as session:
        yield session


@router.post("/api/v1/plugins", status_code=201)
async def register_plugin(
    manifest: PluginManifest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """平台级注册插件：写入 plugin 与 plugin_version（重复注册返回 409）。"""
    for spec in manifest.extension_points:
        try:
            validate_handler(spec.handler)
        except ValueError as exc:
            raise InvalidHandlerError(str(exc)) from exc

    existing = await session.get(Plugin, manifest.id)
    if existing is not None:
        raise ConflictError(f"插件已存在：{manifest.id}")

    session.add(Plugin(id=manifest.id, name=manifest.name))
    session.add(
        PluginVersion(
            id=uuid4(),
            plugin_id=manifest.id,
            version=manifest.version,
            api_version=manifest.api_version,
            manifest=manifest.model_dump(),
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"插件已存在：{manifest.id}") from exc
    return {"id": manifest.id, "version": manifest.version, "status": "active"}


@router.post("/api/v1/plugins/{plugin_id}/install")
async def install_plugin(
    plugin_id: str,
    x_tenant_id: TenantIdHeader,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """为请求头 X-Tenant-Id 指定租户安装插件（幂等）。"""
    plugin = await session.get(Plugin, plugin_id)
    if plugin is None:
        raise NotFoundError(f"插件未注册：{plugin_id}")
    version_row = await session.scalar(
        select(PluginVersion)
        .where(PluginVersion.plugin_id == plugin_id)
        .order_by(PluginVersion.version.desc())
        .limit(1)
    )
    if version_row is None:
        raise NotFoundError(f"插件无可用版本：{plugin_id}")

    await set_tenant(session, x_tenant_id)
    installed = await session.scalar(
        select(TenantPlugin).where(
            TenantPlugin.tenant_id == x_tenant_id,
            TenantPlugin.plugin_id == plugin_id,
        )
    )
    if installed is None:
        installed = TenantPlugin(
            id=uuid4(),
            tenant_id=x_tenant_id,
            plugin_id=plugin_id,
            version=version_row.version,
            enabled=False,
            config={},
        )
        session.add(installed)
        try:
            await session.commit()
        except IntegrityError:
            # 并发重复安装：回滚后重读已存在记录（幂等）
            await session.rollback()
            await set_tenant(session, x_tenant_id)
            installed = await session.scalar(
                select(TenantPlugin).where(
                    TenantPlugin.tenant_id == x_tenant_id,
                    TenantPlugin.plugin_id == plugin_id,
                )
            )
    if installed is None:
        raise NotFoundError(f"插件安装记录不存在：{plugin_id}")
    return {
        "plugin_id": plugin_id,
        "version": installed.version,
        "enabled": installed.enabled,
    }


@router.post("/api/v1/plugins/{plugin_id}/enable")
async def enable_plugin(
    plugin_id: str,
    x_tenant_id: TenantIdHeader,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """启用当前租户已安装的插件（幂等）。"""
    await set_tenant(session, x_tenant_id)
    installed = await session.scalar(
        select(TenantPlugin).where(
            TenantPlugin.tenant_id == x_tenant_id,
            TenantPlugin.plugin_id == plugin_id,
        )
    )
    if installed is None:
        raise NotFoundError(f"当前租户未安装插件：{plugin_id}")
    if not installed.enabled:
        installed.enabled = True
        await session.commit()
    return {
        "plugin_id": plugin_id,
        "version": installed.version,
        "enabled": installed.enabled,
    }


def _find_spec(manifest: dict[str, Any], extension_point: str) -> dict[str, Any] | None:
    for spec in manifest.get("extension_points", []):
        if isinstance(spec, dict) and spec.get("id") == extension_point:
            return spec
    return None


@router.post("/internal/execute")
async def execute_plugins(
    body: ExecuteRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """依次执行租户已启用插件在该扩展点上的 handler；超时/异常写审计日志且不阻断。"""
    await set_tenant(session, body.tenant_id)
    enabled_plugins = list(
        (
            await session.scalars(
                select(TenantPlugin)
                .where(
                    TenantPlugin.tenant_id == body.tenant_id,
                    TenantPlugin.enabled.is_(True),
                )
                .order_by(TenantPlugin.plugin_id)
            )
        ).all()
    )

    request_id = str(uuid4())
    results: list[dict[str, Any]] = []
    for installed in enabled_plugins:
        version_row = await session.scalar(
            select(PluginVersion).where(
                PluginVersion.plugin_id == installed.plugin_id,
                PluginVersion.version == installed.version,
            )
        )
        if version_row is None:
            continue
        spec = _find_spec(version_row.manifest, body.extension_point)
        if spec is None:
            continue

        outcome = await execute_handler(
            spec["handler"],
            body.payload,
            timeout_ms=int(spec.get("timeout_ms", 1000)),
        )
        session.add(
            PluginExecutionLog(
                id=uuid4(),
                tenant_id=body.tenant_id,
                plugin_id=installed.plugin_id,
                version=installed.version,
                extension_point=body.extension_point,
                request_id=request_id,
                duration_ms=outcome.duration_ms,
                status=outcome.status,
                error=outcome.error,
            )
        )
        results.append(
            {
                "plugin_id": installed.plugin_id,
                "status": outcome.status,
                "output": outcome.output,
                "error": outcome.error,
            }
        )

    await session.commit()

    # demo 扩展点 fail-open：超时/异常不阻断主流程；fail-closed 扩展点有失败时 deny
    fail_open = body.extension_point in FAIL_OPEN_EXTENSION_POINTS
    has_failure = any(item["status"] != "ok" for item in results)
    summary = "allow" if (fail_open or not has_failure) else "deny"
    return {"results": results, "outcome": summary}
