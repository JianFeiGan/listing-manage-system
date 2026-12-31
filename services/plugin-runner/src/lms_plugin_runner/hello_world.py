"""hello-world 演示插件 handler。"""

from __future__ import annotations

from typing import Any


def echo(payload: Any) -> dict[str, Any]:
    """原样回显 payload。"""
    return {"echo": payload}


def boom(payload: Any) -> dict[str, Any]:
    """模拟 handler 内部异常。"""
    raise RuntimeError("boom handler failed")
