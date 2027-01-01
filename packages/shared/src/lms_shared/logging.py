import json
import logging
from datetime import UTC, datetime
from typing import Any

from lms_shared.context import get_context


class JsonFormatter(logging.Formatter):
    def __init__(self, service_name: str) -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        ctx = get_context()
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "service": self.service_name,
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": ctx.request_id if ctx else None,
            "trace_id": ctx.trace_id if ctx else None,
            "tenant_id": str(ctx.tenant_id) if ctx and ctx.tenant_id else None,
        }
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(service_name: str, level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(service_name))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    # 压低 httpx/httpcore 请求日志级别，避免平台请求 URL query 中的密钥进入日志
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
