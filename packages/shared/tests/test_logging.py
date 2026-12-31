import json
import logging
from uuid import uuid4

from lms_shared.context import RequestContext, reset_context, set_context
from lms_shared.logging import JsonFormatter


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
