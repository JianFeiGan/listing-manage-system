from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from lms_plugin_sdk.types import MAX_TIMEOUT_MS


class ExtensionPointSpec(BaseModel):
    """扩展点声明：插件通过它向核心系统注册可被调用的处理函数。"""

    id: str
    type: Literal["sync", "async"] = "sync"
    handler: str
    timeout_ms: int = Field(default=1000, gt=0, le=MAX_TIMEOUT_MS)


class PluginManifest(BaseModel):
    """插件清单（版本化契约，随插件一同发布）。"""

    id: str
    name: str
    version: str
    api_version: str = "1"
    extension_points: list[ExtensionPointSpec] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    config_schema: dict[str, Any] | None = None
