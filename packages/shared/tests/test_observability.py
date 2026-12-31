from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from lms_shared.context import get_context
from lms_shared.observability import setup_observability


def _metric_value(text: str, name: str) -> float | None:
    """从 Prometheus 文本中取指定完整指标行的值。"""
    for line in text.splitlines():
        if line.startswith(name + " "):
            return float(line.rsplit(" ", 1)[1])
    return None


def test_metrics_endpoint_and_trace_header() -> None:
    app = FastAPI()
    setup_observability(app, "demo")

    @app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(app)
    r = client.get("/ping", headers={"traceparent": "00-abc123-def456-01"})
    assert r.status_code == 200
    assert r.headers["X-Trace-Id"] == "abc123"
    m = client.get("/metrics")
    assert m.status_code == 200
    assert "http_requests_total" in m.text


def test_missing_or_malformed_traceparent_generates_trace_id() -> None:
    app = FastAPI()
    setup_observability(app, "demo-trace")

    @app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(app)
    missing = client.get("/ping")
    trace_id = missing.headers["X-Trace-Id"]
    assert len(trace_id) == 32
    UUID(hex=trace_id)

    malformed = client.get("/ping", headers={"traceparent": "bad-header"})
    other = malformed.headers["X-Trace-Id"]
    assert len(other) == 32
    UUID(hex=other)

    empty_segment = client.get("/ping", headers={"traceparent": "00--def456-01"})
    assert len(empty_segment.headers["X-Trace-Id"]) == 32


def test_x_trace_id_header_fallback_when_traceparent_missing_or_invalid() -> None:
    """traceparent 缺失或非法时回退到 X-Trace-Id；两者都缺失时生成 32 位随机 hex。"""
    app = FastAPI()
    setup_observability(app, "demo-trace-fallback")

    @app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(app)
    fallback = client.get("/ping", headers={"X-Trace-Id": "  upstream-trace-1  "})
    assert fallback.headers["X-Trace-Id"] == "upstream-trace-1"

    override = client.get(
        "/ping",
        headers={"traceparent": "malformed", "X-Trace-Id": "fallback-trace"},
    )
    assert override.headers["X-Trace-Id"] == "fallback-trace"

    priority = client.get(
        "/ping",
        headers={"traceparent": "00-validtrace-abc-01", "X-Trace-Id": "should-not-win"},
    )
    assert priority.headers["X-Trace-Id"] == "validtrace"

    empty_header = client.get("/ping", headers={"X-Trace-Id": "   "})
    assert len(empty_header.headers["X-Trace-Id"]) == 32


def test_context_propagation_and_request_id() -> None:
    app = FastAPI()
    setup_observability(app, "demo-ctx")

    @app.get("/ctx")
    def ctx():
        current = get_context()
        assert current is not None
        return {
            "request_id": current.request_id,
            "trace_id": current.trace_id,
        }

    client = TestClient(app)
    r = client.get(
        "/ctx",
        headers={"X-Request-Id": "req-1", "traceparent": "00-trace1-span1-01"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["request_id"] == "req-1"
    assert body["trace_id"] == "trace1"

    # 请求结束后上下文应被重置
    assert get_context() is None


def test_request_counter_labels_use_route_template_and_handle_errors() -> None:
    app = FastAPI()
    setup_observability(app, "demo-counter")

    @app.get("/items/{item_id}")
    def item(item_id: str):
        return {"item_id": item_id}

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom")

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/items/42").status_code == 200
    assert client.get("/not-found").status_code == 404
    assert client.get("/boom").status_code == 500

    text = client.get("/metrics").text
    assert (
        _metric_value(
            text,
            'http_requests_total{method="GET",path="/items/{item_id}",service="demo-counter",status="200"}',
        )
        == 1.0
    )
    assert (
        _metric_value(
            text,
            'http_requests_total{method="GET",path="__unmatched__",service="demo-counter",status="404"}',
        )
        == 1.0
    )
    assert (
        _metric_value(
            text,
            'http_requests_total{method="GET",path="/boom",service="demo-counter",status="500"}',
        )
        == 1.0
    )


def test_setup_observability_idempotent_across_apps() -> None:
    first = FastAPI()
    setup_observability(first, "demo-multi-a")
    second = FastAPI()
    setup_observability(second, "demo-multi-b")

    @first.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(first)
    client.get("/ping")
    client.get("/ping")
    text = client.get("/metrics").text
    assert (
        _metric_value(
            text,
            'http_requests_total{method="GET",path="/ping",service="demo-multi-a",status="200"}',
        )
        == 2.0
    )
