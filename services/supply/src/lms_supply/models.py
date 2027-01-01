from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from lms_shared.db import Base as Base
from sqlalchemy import (
    CHAR,
    CheckConstraint,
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

SCHEMA = "supply"


def _utcnow() -> datetime:
    """UPDATE 时在 Python 侧生成 updated_at，避免数据库侧 onupdate 导致属性过期需再次查询。"""
    return datetime.now(UTC)


class Supplier(Base):
    """供应商档案。"""

    __tablename__ = "supplier"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_supplier_tenant_id_id"),
        UniqueConstraint("tenant_id", "name", name="uq_supplier_tenant_name"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    contact: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    qualifications: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    rating: Mapped[Decimal] = mapped_column(
        Numeric(2, 1), default=Decimal("0"), server_default=text("0")
    )
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourcingOffer(Base):
    """货源报价。"""

    __tablename__ = "sourcing_offer"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sourcing_offer_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "supplier_id",
            "sku_id",
            name="uq_sourcing_offer_tenant_supplier_sku",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["supply.supplier.tenant_id", "supply.supplier.id"],
            name="fk_sourcing_offer_supplier",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    supplier_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    currency: Mapped[str] = mapped_column(CHAR(3))
    moq: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    lead_time_days: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class PurchaseOrder(Base):
    """采购单。"""

    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_purchase_order_tenant_id_id"),
        UniqueConstraint("tenant_id", "code", name="uq_purchase_order_tenant_code"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_purchase_order_tenant_idempotency_key",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["supply.supplier.tenant_id", "supply.supplier.id"],
            name="fk_purchase_order_supplier",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(64))
    supplier_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    currency: Mapped[str] = mapped_column(CHAR(3))
    expected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class PurchaseOrderLine(Base):
    """采购单明细。"""

    __tablename__ = "purchase_order_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_purchase_order_line_tenant_id_id"),
        CheckConstraint(
            "qty > 0 AND received_qty >= 0 AND received_qty <= qty",
            name="ck_purchase_order_line_qty",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "po_id"],
            ["supply.purchase_order.tenant_id", "supply.purchase_order.id"],
            name="fk_purchase_order_line_po",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    po_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    qty: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    received_qty: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApprovalRecord(Base):
    """通用审批记录。"""

    __tablename__ = "approval_record"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_approval_record_tenant_id_id"),
        Index("ix_supply_approval_record_tenant_biz", "tenant_id", "biz_type", "biz_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    biz_type: Mapped[str] = mapped_column(String(32))
    biz_id: Mapped[UUID] = mapped_column(Uuid)
    node: Mapped[str] = mapped_column(String(32))
    approver_id: Mapped[UUID] = mapped_column(Uuid)
    decision: Mapped[str] = mapped_column(String(32))
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PurchaseReturn(Base):
    """采购退货单。"""

    __tablename__ = "purchase_return"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_purchase_return_tenant_id_id"),
        UniqueConstraint("tenant_id", "code", name="uq_purchase_return_tenant_code"),
        ForeignKeyConstraint(
            ["tenant_id", "po_id"],
            ["supply.purchase_order.tenant_id", "supply.purchase_order.id"],
            name="fk_purchase_return_po",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["supply.warehouse.tenant_id", "supply.warehouse.id"],
            name="fk_purchase_return_warehouse",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(64))
    po_id: Mapped[UUID] = mapped_column(Uuid)
    warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class PurchaseReturnLine(Base):
    """采购退货明细。"""

    __tablename__ = "purchase_return_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_purchase_return_line_tenant_id_id"),
        CheckConstraint("qty > 0", name="ck_purchase_return_line_qty"),
        ForeignKeyConstraint(
            ["tenant_id", "return_id"],
            ["supply.purchase_return.tenant_id", "supply.purchase_return.id"],
            name="fk_purchase_return_line_return",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    return_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    qty: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Warehouse(Base):
    """仓库。"""

    __tablename__ = "warehouse"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_warehouse_tenant_id_id"),
        UniqueConstraint("tenant_id", "name", name="uq_warehouse_tenant_name"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InventoryBalance(Base):
    """库存余额（按租户+仓库+SKU 唯一）。"""

    __tablename__ = "inventory_balance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inventory_balance_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "sku_id",
            name="uq_inventory_balance_tenant_warehouse_sku",
        ),
        CheckConstraint(
            "on_hand >= 0 AND available >= 0 AND reserved >= 0 AND in_transit >= 0 "
            "AND frozen >= 0 AND safety_stock >= 0 "
            "AND on_hand = available + reserved + frozen",
            name="ck_inventory_balance_quantities",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["supply.warehouse.tenant_id", "supply.warehouse.id"],
            name="fk_inventory_balance_warehouse",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    on_hand: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    available: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    reserved: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    in_transit: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    frozen: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    safety_stock: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class InventoryLedger(Base):
    """库存流水（append-only，仅记录 on_hand 变动）。"""

    __tablename__ = "inventory_ledger"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inventory_ledger_tenant_id_id"),
        CheckConstraint(
            "qty_delta <> 0 AND before_qty + qty_delta = after_qty",
            name="ck_inventory_ledger_delta",
        ),
        Index(
            "ix_supply_inventory_ledger_tenant_wh_sku_time",
            "tenant_id",
            "warehouse_id",
            "sku_id",
            "occurred_at",
        ),
        Index("ix_supply_inventory_ledger_tenant_ref", "tenant_id", "ref_type", "ref_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    change_type: Mapped[str] = mapped_column(String(32))
    qty_delta: Mapped[int] = mapped_column(Integer)
    before_qty: Mapped[int] = mapped_column(Integer)
    after_qty: Mapped[int] = mapped_column(Integer)
    ref_type: Mapped[str] = mapped_column(String(64))
    ref_id: Mapped[UUID] = mapped_column(Uuid)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class StockTransfer(Base):
    """库存调拨单。"""

    __tablename__ = "stock_transfer"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_stock_transfer_tenant_id_id"),
        UniqueConstraint("tenant_id", "code", name="uq_stock_transfer_tenant_code"),
        ForeignKeyConstraint(
            ["tenant_id", "from_warehouse_id"],
            ["supply.warehouse.tenant_id", "supply.warehouse.id"],
            name="fk_stock_transfer_from_warehouse",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_warehouse_id"],
            ["supply.warehouse.tenant_id", "supply.warehouse.id"],
            name="fk_stock_transfer_to_warehouse",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(64))
    from_warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    to_warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class StockTransferLine(Base):
    """库存调拨明细。"""

    __tablename__ = "stock_transfer_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_stock_transfer_line_tenant_id_id"),
        CheckConstraint("qty > 0", name="ck_stock_transfer_line_qty"),
        ForeignKeyConstraint(
            ["tenant_id", "transfer_id"],
            ["supply.stock_transfer.tenant_id", "supply.stock_transfer.id"],
            name="fk_stock_transfer_line_transfer",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    transfer_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    qty: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class StockCount(Base):
    """库存盘点单。"""

    __tablename__ = "stock_count"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_stock_count_tenant_id_id"),
        UniqueConstraint("tenant_id", "code", name="uq_stock_count_tenant_code"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["supply.warehouse.tenant_id", "supply.warehouse.id"],
            name="fk_stock_count_warehouse",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    code: Mapped[str] = mapped_column(String(64))
    warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class StockCountLine(Base):
    """库存盘点明细。"""

    __tablename__ = "stock_count_line"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_stock_count_line_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "count_id"],
            ["supply.stock_count.tenant_id", "supply.stock_count.id"],
            name="fk_stock_count_line_count",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    count_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    book_qty: Mapped[int] = mapped_column(Integer)
    counted_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryReconciliation(Base):
    """平台库存对账主表。"""

    __tablename__ = "inventory_reconciliation"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inventory_reconciliation_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["supply.warehouse.tenant_id", "supply.warehouse.id"],
            name="fk_inventory_reconciliation_warehouse",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    warehouse_id: Mapped[UUID] = mapped_column(Uuid)
    source: Mapped[str] = mapped_column(
        String(32), default="platform", server_default=text("'platform'")
    )
    status: Mapped[str] = mapped_column(
        String(32), default="completed", server_default=text("'completed'")
    )
    total: Mapped[int] = mapped_column(Integer)
    mismatched: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryReconciliationItem(Base):
    """平台库存对账明细。"""

    __tablename__ = "inventory_reconciliation_item"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "id", name="uq_inventory_reconciliation_item_tenant_id_id"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reconciliation_id"],
            [
                "supply.inventory_reconciliation.tenant_id",
                "supply.inventory_reconciliation.id",
            ],
            name="fk_inventory_reconciliation_item_reconciliation",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    reconciliation_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    local_qty: Mapped[int] = mapped_column(Integer)
    platform_qty: Mapped[int] = mapped_column(Integer)
    diff_qty: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryOpeningImport(Base):
    """期初库存导入记录（幂等与失败行留痕）。"""

    __tablename__ = "inventory_opening_import"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inventory_opening_import_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "import_key", name="uq_inventory_opening_import_tenant_key"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    import_key: Mapped[str] = mapped_column(String(128))
    batch_id: Mapped[UUID] = mapped_column(Uuid)
    total: Mapped[int] = mapped_column(Integer)
    succeeded: Mapped[int] = mapped_column(Integer)
    failed: Mapped[int] = mapped_column(Integer)
    failures: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LogisticsChannel(Base):
    """物流渠道/货代。"""

    __tablename__ = "logistics_channel"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_logistics_channel_tenant_id_id"),
        UniqueConstraint("tenant_id", "name", name="uq_logistics_channel_tenant_name"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    carrier: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class Shipment(Base):
    """发货单/货件。"""

    __tablename__ = "shipment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_shipment_tenant_id_id"),
        UniqueConstraint("tenant_id", "shipment_no", name="uq_shipment_tenant_shipment_no"),
        ForeignKeyConstraint(
            ["tenant_id", "channel_id"],
            ["supply.logistics_channel.tenant_id", "supply.logistics_channel.id"],
            name="fk_shipment_channel",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    shipment_no: Mapped[str] = mapped_column(String(64))
    channel_id: Mapped[UUID] = mapped_column(Uuid)
    ref_type: Mapped[str] = mapped_column(
        String(32), default="manual", server_default=text("'manual'")
    )
    ref_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    tracking_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="planned", server_default=text("'planned'")
    )
    cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default=text("0")
    )
    currency: Mapped[str] = mapped_column(
        CHAR(3), default="CNY", server_default=text("'CNY'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=_utcnow
    )


class ShipmentItem(Base):
    """发货单明细。"""

    __tablename__ = "shipment_item"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_shipment_item_tenant_id_id"),
        CheckConstraint(
            "planned_qty > 0 AND packed_qty >= 0 AND packed_qty <= planned_qty",
            name="ck_shipment_item_packed_qty",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "shipment_id"],
            ["supply.shipment.tenant_id", "supply.shipment.id"],
            name="fk_shipment_item_shipment",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    shipment_id: Mapped[UUID] = mapped_column(Uuid)
    sku_id: Mapped[UUID] = mapped_column(Uuid)
    planned_qty: Mapped[int] = mapped_column(Integer)
    packed_qty: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    carton_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TrackingEvent(Base):
    """物流轨迹事件。"""

    __tablename__ = "tracking_event"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tracking_event_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "shipment_id"],
            ["supply.shipment.tenant_id", "supply.shipment.id"],
            name="fk_tracking_event_shipment",
        ),
        Index(
            "ix_supply_tracking_event_tenant_shipment_time",
            "tenant_id",
            "shipment_id",
            "happened_at",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid)
    shipment_id: Mapped[UUID] = mapped_column(Uuid)
    happened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    description: Mapped[str] = mapped_column(String(500))
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
