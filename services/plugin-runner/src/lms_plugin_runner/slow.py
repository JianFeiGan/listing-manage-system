"""超时演示插件 handler。"""

from __future__ import annotations

import time
from typing import Any


def run(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """睡眠超过 timeout_ms 以触发超时。"""
    delay_ms = 2000
    if payload and isinstance(payload.get("sleep_ms"), int):
        delay_ms = payload["sleep_ms"]
    time.sleep(delay_ms / 1000.0)
    return {"slept_ms": delay_ms}
