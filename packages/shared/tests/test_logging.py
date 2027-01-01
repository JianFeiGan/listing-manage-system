import json
import logging
from uuid import uuid4

from lms_shared.context import RequestContext, reset_context, set_context
from lms_shared.logging import JsonFormatter, configure_logging


def test_json_formatter_includes_context_fields() -> None:
    token = set_context(RequestContext(request_id="r1", trace_id="t1", tenant_id=uuid4()))
    try:
        record = logging.LogRecord("lms", logging.INFO, __file__, 1, "hello", (), None)
        payload = json.loads(JsonFormatter("identity").format(record))
        assert payload["service"] == "identity"
        assert payload["msg"] == "hello"
        assert payload["request_id"] == "r1"
        assert payload["trace_id"] == "t1"
        assert payload["tenant_id"] is not None
    finally:
        reset_context(token)


def test_context_default_is_none() -> None:
    from lms_shared.context import get_context

    assert get_context() is None


def test_configure_logging_silences_httpx_request_loggers() -> None:
    """httpx/httpcore 的 INFO 请求日志会带出 URL query 中的密钥，统一压到 WARNING。"""
    root = logging.getLogger()
    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")
    prev_handlers = root.handlers[:]
    prev_level = root.level
    prev_httpx = httpx_logger.level
    prev_httpcore = httpcore_logger.level
    try:
        configure_logging("test")
        assert httpx_logger.level == logging.WARNING
        assert httpcore_logger.level == logging.WARNING
    finally:
        root.handlers[:] = prev_handlers
        root.setLevel(prev_level)
        httpx_logger.setLevel(prev_httpx)
        httpcore_logger.setLevel(prev_httpcore)
