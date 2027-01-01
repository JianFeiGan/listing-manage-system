from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from lms_shared.db import Base as Base
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

SCHEMA = "product"


def _utcnow() -> datetime:
    """UPDATE 时在 Python 侧生成 updated_at，避免数据库侧 onupdate 导致属性过期需再次查询。"""
    return datetime.now(UTC)


class DevelopmentProject(Base):
    """产品开发项目（选品立项）。"""

    __tablename__ = "development_project"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_development_project_tenant_id_id"),
        Index("ix_product_development_project_tenant_id", "tenant_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    target_market: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target_platform: Mapped[str | None] = mapped_column(String(50), nullable=True)
    target_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    owner_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="draft", server_default=text("'draft'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class DevelopmentTask(Base):
    """开发项目下的任务。"""

    __tablename__ = "development_task"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["product.development_project.tenant_id", "product.development_project.id"],
            name="fk_development_task_project",
        ),
        Index("ix_product_development_task_tenant_id", "tenant_id"),
        Index("ix_product_development_task_project_id", "project_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    project_id: Mapped[UUID] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(200))
    assignee_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="todo", server_default=text("'todo'")
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Sample(Base):
    """开发项目的样品记录。"""

    __tablename__ = "sample"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["product.development_project.tenant_id", "product.development_project.id"],
            name="fk_sample_project",
        ),
        Index("ix_product_sample_tenant_id", "tenant_id"),
        Index("ix_product_sample_project_id", "project_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    project_id: Mapped[UUID] = mapped_column(Uuid)
    stage: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(
        String(32), default="requested", server_default=text("'requested'")
    )
    result: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReviewRecord(Base):
    """开发项目评审记录。"""

    __tablename__ = "review_record"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["product.development_project.tenant_id", "product.development_project.id"],
            name="fk_review_record_project",
        ),
        Index("ix_product_review_record_tenant_id", "tenant_id"),
        Index("ix_product_review_record_project_id", "project_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    project_id: Mapped[UUID] = mapped_column(Uuid)
    reviewer_id: Mapped[UUID] = mapped_column(Uuid)
    decision: Mapped[str] = mapped_column(String(32))
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Category(Base):
    """商品类目（树形，path 为从根到当前节点的名称路径）。"""

    __tablename__ = "category"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_category_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["product.category.tenant_id", "product.category.id"],
            name="fk_category_parent",
        ),
        Index("ix_product_category_tenant_id", "tenant_id"),
        Index("ix_product_category_parent_id", "parent_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    parent_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    path: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Attribute(Base):
    """类目属性定义。"""

    __tablename__ = "attribute"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["product.category.tenant_id", "product.category.id"],
            name="fk_attribute_category",
        ),
        Index("ix_product_attribute_tenant_id", "tenant_id"),
        Index("ix_product_attribute_category_id", "category_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    category_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(32))
    required: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Spu(Base):
    """标准商品单元（SPU）。"""

    __tablename__ = "spu"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_spu_tenant_code"),
        UniqueConstraint("tenant_id", "id", name="uq_spu_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["product.category.tenant_id", "product.category.id"],
            name="fk_spu_category",
        ),
        Index("ix_product_spu_tenant_id", "tenant_id"),
        Index("ix_product_spu_category_id", "category_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200))
    category_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="draft", server_default=text("'draft'")
    )
    i18n: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    cost_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    sale_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str] = mapped_column(
        String(3), default="CNY", server_default=text("'CNY'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class Sku(Base):
    """库存单元（SKU）。"""

    __tablename__ = "sku"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_sku_tenant_code"),
        ForeignKeyConstraint(
            ["tenant_id", "spu_id"],
            ["product.spu.tenant_id", "product.spu.id"],
            name="fk_sku_spu",
        ),
        Index("ix_product_sku_tenant_id", "tenant_id"),
        Index("ix_product_sku_spu_id", "spu_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    spu_id: Mapped[UUID] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(100))
    barcode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    spec: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(32), default="draft", server_default=text("'draft'")
    )
    cost_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    sale_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class ProductImage(Base):
    """SPU 商品图片。"""

    __tablename__ = "product_image"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "spu_id"],
            ["product.spu.tenant_id", "product.spu.id"],
            name="fk_product_image_spu",
        ),
        Index("ix_product_product_image_tenant_id", "tenant_id"),
        Index("ix_product_product_image_spu_id", "spu_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    spu_id: Mapped[UUID] = mapped_column(Uuid)
    url: Mapped[str] = mapped_column(String(1000))
    kind: Mapped[str] = mapped_column(String(32), default="main", server_default=text("'main'"))
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ChannelMapping(Base):
    """SPU 与平台的渠道字段映射。"""

    __tablename__ = "channel_mapping"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "spu_id", "platform", name="uq_channel_mapping_tenant_spu_platform"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "spu_id"],
            ["product.spu.tenant_id", "product.spu.id"],
            name="fk_channel_mapping_spu",
        ),
        Index("ix_product_channel_mapping_tenant_id", "tenant_id"),
        Index("ix_product_channel_mapping_spu_id", "spu_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    spu_id: Mapped[UUID] = mapped_column(Uuid)
    platform: Mapped[str] = mapped_column(String(50))
    channel_fields: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class SpuImportRecord(Base):
    """SPU 批量导入记录（幂等键与逐行结果）。"""

    __tablename__ = "spu_import_record"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_spu_import_record_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "import_key", name="uq_spu_import_record_tenant_key"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    import_key: Mapped[str] = mapped_column(String(128))
    total: Mapped[int] = mapped_column(Integer)
    succeeded: Mapped[int] = mapped_column(Integer)
    failed: Mapped[int] = mapped_column(Integer)
    failures: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
