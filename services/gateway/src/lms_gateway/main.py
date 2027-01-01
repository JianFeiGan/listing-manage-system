from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from lms_shared.context import get_context, set_context
from lms_shared.errors import AppError
from lms_shared.logging import configure_logging
from lms_shared.observability import setup_observability
from redis.asyncio import Redis

from lms_gateway.auth import PUBLIC_PATHS, TokenPayload, verify_token
from lms_gateway.rate_limit import check_rate_limit
from lms_gateway.routing import resolve_upstream
from lms_gateway.settings import GatewaySettings, get_settings

# 需剥离的客户端可伪造头：身份头由网关注入，trace 头由网关重写
_STRIPPED_HEADERS = (
    "X-User-Id",
    "X-Tenant-Id",
    "X-Platform-Admin-Id",
    "X-Internal-Token",
    "traceparent",
    "X-Trace-Id",
)

# 转发响应时剔除 hop-by-hop 头及已由 httpx 解压/重算的头
_EXCLUDED_RESPONSE_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-encoding",
    "content-length",
}


def _get_redis(app: FastAPI, settings: GatewaySettings) -> Redis:
    client: Redis | None = getattr(app.state, "redis", None)
    if client is None:
        client = Redis.from_url(settings.redis_url, decode_responses=True)
        app.state.redis = client
    return client


def _is_trace_id_32_hex(trace_id: str) -> bool:
    """W3C traceparent 要求 trace-id 为 32 位十六进制。"""
    if len(trace_id) != 32:
        return False
    try:
        int(trace_id, 16)
    except ValueError:
        return False
    return True


def _build_upstream_headers(
    request: Request,
    payload: TokenPayload | None,
    request_id: str,
    trace_id: str,
) -> dict[str, str]:
    headers = httpx.Headers(dict(request.headers))
    for name in _STRIPPED_HEADERS:
        if name in headers:
            del headers[name]

    if payload is not None:
        if payload.scope == "platform":
            headers["X-Platform-Admin-Id"] = str(payload.sub)
        else:
            headers["X-User-Id"] = str(payload.sub)
            if payload.tenant_id is not None:
                headers["X-Tenant-Id"] = str(payload.tenant_id)

    headers["X-Request-Id"] = request_id
    headers["X-Trace-Id"] = trace_id
    # 32 位 hex trace_id 生成网关自己的 traceparent（新 span-id），不再透传客户端 traceparent
    if _is_trace_id_32_hex(trace_id):
        headers["traceparent"] = f"00-{trace_id}-0000000000000001-01"
    return dict(headers.items())


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging("gateway")
    yield
    client: Redis | None = getattr(app.state, "redis", None)
    if client is not None:
        await client.aclose()
        app.state.redis = None


def create_app() -> FastAPI:
    application = FastAPI(title="lms-gateway", lifespan=lifespan)
    setup_observability(application, "gateway")

    @application.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @application.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/readyz")
    async def readyz() -> dict[str, str]:
        return {"status": "ready"}

    @application.api_route(
        "/{full_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    )
    async def proxy(request: Request, full_path: str) -> Response:
        path = "/" + full_path
        if not path.startswith("/api/v1/"):
            return JSONResponse(
                status_code=404, content={"code": "NOT_FOUND", "message": "路径不存在"}
            )

        settings = get_settings()
        payload: TokenPayload | None = None
        if path not in PUBLIC_PATHS:
            payload = verify_token(request.headers.get("Authorization"), settings)
            # 认证通过后把租户/用户写入请求上下文，供结构化日志等使用
            ctx = get_context()
            if ctx is not None:
                if payload.tenant_id is not None:
                    set_context(
                        replace(ctx, tenant_id=payload.tenant_id, user_id=payload.sub)
                    )
                else:
                    set_context(replace(ctx, user_id=payload.sub))

        ctx = get_context()
        request_id = (
            ctx.request_id
            if ctx is not None
            else (request.headers.get("X-Request-Id") or str(uuid4()))
        )
        trace_id = (
            ctx.trace_id
            if ctx is not None
            else (request.headers.get("X-Trace-Id") or uuid4().hex)
        )
        # 网关应部署在 nginx 之后（nginx 强制覆盖 X-Real-IP=$remote_addr）；直连仅限本地开发
        client_ip = request.headers.get("X-Real-IP") or (
            request.client.host if request.client is not None else "unknown"
        )
        if payload is not None:
            subject = (
                str(payload.tenant_id)
                if payload.tenant_id is not None
                else f"admin:{payload.sub}"
            )
        else:
            subject = client_ip
        allowed, retry_after = await check_rate_limit(
            _get_redis(request.app, settings),
            subject=subject,
            limit=settings.rate_limit_per_minute,
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"code": "RATE_LIMITED", "message": "请求过于频繁"},
                headers={"Retry-After": str(retry_after), "X-Request-Id": request_id},
            )

        target = resolve_upstream(path, settings).rstrip("/") + path
        if request.url.query:
            target = f"{target}?{request.url.query}"
        headers = _build_upstream_headers(request, payload, request_id, trace_id)
        body = await request.body()

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            upstream_resp = await http_client.request(
                request.method, target, content=body, headers=headers
            )

        response_headers = {
            k: v
            for k, v in upstream_resp.headers.items()
            if k.lower() not in _EXCLUDED_RESPONSE_HEADERS
        }
        response_headers["X-Request-Id"] = request_id
        return Response(
            content=upstream_resp.content,
            status_code=upstream_resp.status_code,
            headers=response_headers,
        )

    return application


app = create_app()
