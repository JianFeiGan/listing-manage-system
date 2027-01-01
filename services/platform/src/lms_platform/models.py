from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from lms_shared.db import Base as Base
from sqlalchemy import (
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

SCHEMA = "platform"


def _utcnow() -> datetime:
    """UPDATE 时在 Python 侧生成 updated_at，避免数据库侧 onupdate 导致属性过期需再次查询。"""
    return datetime.now(UTC)


class PlatformAccount(Base):
    """平台账号（一组平台店铺归属的账号主体）。"""

    __tablename__ = "platform_account"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_platform_account_tenant_id_id"),
        Index("ix_platform_platform_account_tenant_id", "tenant_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    platform: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class Shop(Base):
    """平台店铺。"""

    __tablename__ = "shop"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_shop_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "platform_account_id",
            "external_id",
            name="uq_shop_tenant_account_external",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "platform_account_id"],
            [f"{SCHEMA}.platform_account.tenant_id", f"{SCHEMA}.platform_account.id"],
            name="fk_shop_platform_account",
        ),
        Index("ix_platform_shop_tenant_id", "tenant_id"),
        Index("ix_platform_shop_platform_account_id", "platform_account_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    platform_account_id: Mapped[UUID] = mapped_column(Uuid)
    external_id: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    marketplace: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default=text("'pending'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class Credential(Base):
    """平台应用凭据（client_id / client_secret 加密落库）。"""

    __tablename__ = "credential"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "platform", name="uq_credential_tenant_platform"
        ),
        Index("ix_platform_credential_tenant_id", "tenant_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    platform: Mapped[str] = mapped_column(String(32))
    client_id_enc: Mapped[str] = mapped_column(Text)
    client_secret_enc: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class Authorization(Base):
    """店铺授权 token（密文落库）。"""

    __tablename__ = "authorization"
    __table_args__ = (
        UniqueConstraint("tenant_id", "shop_id", name="uq_authorization_tenant_shop"),
        ForeignKeyConstraint(
            ["tenant_id", "shop_id"],
            [f"{SCHEMA}.shop.tenant_id", f"{SCHEMA}.shop.id"],
            name="fk_authorization_shop",
        ),
        Index("ix_platform_authorization_tenant_id", "tenant_id"),
        Index("ix_platform_authorization_shop_id", "shop_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    shop_id: Mapped[UUID] = mapped_column(Uuid)
    access_token_enc: Mapped[str] = mapped_column(Text)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class RateLimitQuota(Base):
    """平台接口限流配额使用记录。"""

    __tablename__ = "rate_limit_quota"
    __table_args__ = (
        Index(
            "ix_rate_limit_quota_tenant_platform_endpoint",
            "tenant_id",
            "platform",
            "endpoint",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    platform: Mapped[str] = mapped_column(String(32))
    shop_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    endpoint: Mapped[str] = mapped_column(String(200))
    window: Mapped[str] = mapped_column(String(32))
    limit: Mapped[int] = mapped_column(Integer)
    used: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
