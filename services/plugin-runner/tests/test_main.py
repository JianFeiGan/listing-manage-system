from __future__ import annotations

import logging

from fastapi.testclient import TestClient


def test_lifespan_configures_json_logging() -> None:
    """启动 lifespan 时配置结构化 JSON 日志（不在 import 阶段配置）。"""
    # 延迟导入：避免 collection 阶段把 plugin 模型注册进共享 Base.metadata
    from lms_plugin_runner.main import app

    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 200

    handler = logging.getLogger().handlers[0]
    assert handler.formatter is not None
    assert handler.formatter.__class__.__name__ == "JsonFormatter"
    assert getattr(handler.formatter, "service_name", None) == "plugin_runner"
