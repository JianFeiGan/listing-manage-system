from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from lms_shared.db import Base as Base
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

SCHEMA = "plugin"


class Plugin(Base):
    """插件注册信息（平台级全局表，不启用 RLS）。"""

    __tablename__ = "plugin"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    owner_type: Mapped[str] = mapped_column(
        String(32), default="platform", server_default=text("'platform'")
    )
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )


class PluginVersion(Base):
    """插件版本与清单（平台级全局表，不启用 RLS）。"""

    __tablename__ = "plugin_version"
    __table_args__ = (
        UniqueConstraint("plugin_id", "version", name="uq_plugin_version_plugin_version"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    plugin_id: Mapped[str] = mapped_column(
        String(100), ForeignKey("plugin.plugin.id"), index=True
    )
    version: Mapped[str] = mapped_column(String(50))
    api_version: Mapped[str] = mapped_column(String(20))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB)
    package_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )


class TenantPlugin(Base):
    """租户已安装插件（带 tenant_id，受 RLS 隔离）。"""

    __tablename__ = "tenant_plugin"
    __table_args__ = (
        UniqueConstraint("tenant_id", "plugin_id", name="uq_tenant_plugin_tenant_plugin"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    plugin_id: Mapped[str] = mapped_column(
        String(100), ForeignKey("plugin.plugin.id"), index=True
    )
    version: Mapped[str] = mapped_column(String(50))
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    installed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PluginExecutionLog(Base):
    """插件执行审计日志（带 tenant_id，受 RLS 隔离）。"""

    __tablename__ = "plugin_execution_log"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    plugin_id: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(50))
    extension_point: Mapped[str] = mapped_column(String(100))
    request_id: Mapped[str] = mapped_column(String(100))
    duration_ms: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
