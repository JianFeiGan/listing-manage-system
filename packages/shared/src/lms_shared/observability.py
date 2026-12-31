from __future__ import annotations

from uuid import uuid4

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest
from starlette.middleware.base import RequestResponseEndpoint

from lms_shared.context import RequestContext, reset_context, set_context

# 模块级单例注册表，避免多次调用 setup_observability 时重复注册指标
_REGISTRY = CollectorRegistry()
_HTTP_REQUESTS: Counter | None = None


def _http_requests_counter() -> Counter:
    global _HTTP_REQUESTS
    if _HTTP_REQUESTS is None:
        _HTTP_REQUESTS = Counter(
            "http_requests_total",
            "HTTP 请求总数",
            ["service", "method", "path", "status"],
            registry=_REGISTRY,
        )
    return _HTTP_REQUESTS


def _parse_trace_id(traceparent: str | None, trace_header: str | None = None) -> str:
    """取 trace_id：合法 traceparent 优先，其次上游 X-Trace-Id，否则生成新的。"""
    if traceparent:
        parts = traceparent.split("-")
        if len(parts) >= 4 and parts[1]:
            return parts[1]
    if trace_header and trace_header.strip():
        return trace_header.strip()
    return uuid4().hex


def setup_observability(app: FastAPI, service_name: str) -> None:
    counter = _http_requests_counter()

    @app.get("/metrics")
    def metrics() -> Response:
        return Response(content=generate_latest(_REGISTRY), media_type=CONTENT_TYPE_LATEST)

    @app.middleware("http")
    async def _observability_middleware(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = request.headers.get("X-Request-Id") or str(uuid4())
        trace_id = _parse_trace_id(
            request.headers.get("traceparent"), request.headers.get("X-Trace-Id")
        )
        token = set_context(RequestContext(request_id=request_id, trace_id=trace_id))
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Trace-Id"] = trace_id
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", None) or "__unmatched__"
            counter.labels(
                service=service_name,
                method=request.method,
                path=path,
                status=str(status),
            ).inc()
            reset_context(token)
