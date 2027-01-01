"""supply 初始表（21 张）

Revision ID: 0001_supply_init
Revises:
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_supply_init"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "supply"

# 建表顺序与依赖一致（父表先于子表），downgrade 反向删除
_TABLES = (
    "supplier",
    "warehouse",
    "sourcing_offer",
    "purchase_order",
    "purchase_order_line",
    "approval_record",
    "purchase_return",
    "purchase_return_line",
    "inventory_balance",
    "inventory_ledger",
    "stock_transfer",
    "stock_transfer_line",
    "stock_count",
    "stock_count_line",
    "inventory_reconciliation",
    "inventory_reconciliation_item",
    "inventory_opening_import",
    "logistics_channel",
    "shipment",
    "shipment_item",
    "tracking_event",
)


def _id_column() -> sa.Column[sa.Uuid]:
    return sa.Column(
        "id",
        sa.Uuid(),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _tenant_column() -> sa.Column[sa.Uuid]:
    return sa.Column("tenant_id", sa.Uuid(), nullable=False)


def _created_at_column() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def _updated_at_column() -> sa.Column[sa.DateTime]:
    return sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True)


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")

    op.create_table(
        "supplier",
        _id_column(),
        _tenant_column(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "contact",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "qualifications",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("rating", sa.Numeric(2, 1), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'active'"), nullable=False
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_supplier_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_supplier_tenant_name"),
        schema=SCHEMA,
    )

    op.create_table(
        "warehouse",
        _id_column(),
        _tenant_column(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'active'"), nullable=False
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_warehouse_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_warehouse_tenant_name"),
        schema=SCHEMA,
    )

    op.create_table(
        "sourcing_offer",
        _id_column(),
        _tenant_column(),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("price", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("moq", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("lead_time_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            [f"{SCHEMA}.supplier.tenant_id", f"{SCHEMA}.supplier.id"],
            name="fk_sourcing_offer_supplier",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sourcing_offer_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "supplier_id",
            "sku_id",
            name="uq_sourcing_offer_tenant_supplier_sku",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "purchase_order",
        _id_column(),
        _tenant_column(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("total_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("expected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remark", sa.String(length=500), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            [f"{SCHEMA}.supplier.tenant_id", f"{SCHEMA}.supplier.id"],
            name="fk_purchase_order_supplier",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_purchase_order_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_purchase_order_tenant_code"),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_purchase_order_tenant_idempotency_key",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "purchase_order_line",
        _id_column(),
        _tenant_column(),
        sa.Column("po_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(18, 4), nullable=False),
        sa.Column("received_qty", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _created_at_column(),
        sa.CheckConstraint(
            "qty > 0 AND received_qty >= 0 AND received_qty <= qty",
            name="ck_purchase_order_line_qty",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "po_id"],
            [f"{SCHEMA}.purchase_order.tenant_id", f"{SCHEMA}.purchase_order.id"],
            name="fk_purchase_order_line_po",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_purchase_order_line_tenant_id_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "approval_record",
        _id_column(),
        _tenant_column(),
        sa.Column("biz_type", sa.String(length=32), nullable=False),
        sa.Column("biz_id", sa.Uuid(), nullable=False),
        sa.Column("node", sa.String(length=32), nullable=False),
        sa.Column("approver_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.String(length=500), nullable=True),
        _created_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_approval_record_tenant_id_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_supply_approval_record_tenant_biz",
        "approval_record",
        ["tenant_id", "biz_type", "biz_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "purchase_return",
        _id_column(),
        _tenant_column(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("po_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("reason", sa.String(length=500), nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "po_id"],
            [f"{SCHEMA}.purchase_order.tenant_id", f"{SCHEMA}.purchase_order.id"],
            name="fk_purchase_return_po",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            [f"{SCHEMA}.warehouse.tenant_id", f"{SCHEMA}.warehouse.id"],
            name="fk_purchase_return_warehouse",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_purchase_return_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_purchase_return_tenant_code"),
        schema=SCHEMA,
    )

    op.create_table(
        "purchase_return_line",
        _id_column(),
        _tenant_column(),
        sa.Column("return_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(18, 4), nullable=False),
        _created_at_column(),
        sa.CheckConstraint("qty > 0", name="ck_purchase_return_line_qty"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "return_id"],
            [f"{SCHEMA}.purchase_return.tenant_id", f"{SCHEMA}.purchase_return.id"],
            name="fk_purchase_return_line_return",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_purchase_return_line_tenant_id_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "inventory_balance",
        _id_column(),
        _tenant_column(),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("on_hand", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("available", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("reserved", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("in_transit", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("frozen", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("safety_stock", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.CheckConstraint(
            "on_hand >= 0 AND available >= 0 AND reserved >= 0 AND in_transit >= 0 "
            "AND frozen >= 0 AND safety_stock >= 0 "
            "AND on_hand = available + reserved + frozen",
            name="ck_inventory_balance_quantities",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            [f"{SCHEMA}.warehouse.tenant_id", f"{SCHEMA}.warehouse.id"],
            name="fk_inventory_balance_warehouse",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inventory_balance_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "sku_id",
            name="uq_inventory_balance_tenant_warehouse_sku",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "inventory_ledger",
        _id_column(),
        _tenant_column(),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("change_type", sa.String(length=32), nullable=False),
        sa.Column("qty_delta", sa.Integer(), nullable=False),
        sa.Column("before_qty", sa.Integer(), nullable=False),
        sa.Column("after_qty", sa.Integer(), nullable=False),
        sa.Column("ref_type", sa.String(length=64), nullable=False),
        sa.Column("ref_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        _created_at_column(),
        sa.CheckConstraint(
            "qty_delta <> 0 AND before_qty + qty_delta = after_qty",
            name="ck_inventory_ledger_delta",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inventory_ledger_tenant_id_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_supply_inventory_ledger_tenant_wh_sku_time",
        "inventory_ledger",
        ["tenant_id", "warehouse_id", "sku_id", "occurred_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_supply_inventory_ledger_tenant_ref",
        "inventory_ledger",
        ["tenant_id", "ref_type", "ref_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "stock_transfer",
        _id_column(),
        _tenant_column(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("from_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("to_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'draft'"), nullable=False
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "from_warehouse_id"],
            [f"{SCHEMA}.warehouse.tenant_id", f"{SCHEMA}.warehouse.id"],
            name="fk_stock_transfer_from_warehouse",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "to_warehouse_id"],
            [f"{SCHEMA}.warehouse.tenant_id", f"{SCHEMA}.warehouse.id"],
            name="fk_stock_transfer_to_warehouse",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_stock_transfer_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_stock_transfer_tenant_code"),
        schema=SCHEMA,
    )

    op.create_table(
        "stock_transfer_line",
        _id_column(),
        _tenant_column(),
        sa.Column("transfer_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        _created_at_column(),
        sa.CheckConstraint("qty > 0", name="ck_stock_transfer_line_qty"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "transfer_id"],
            [f"{SCHEMA}.stock_transfer.tenant_id", f"{SCHEMA}.stock_transfer.id"],
            name="fk_stock_transfer_line_transfer",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_stock_transfer_line_tenant_id_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "stock_count",
        _id_column(),
        _tenant_column(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'draft'"), nullable=False
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            [f"{SCHEMA}.warehouse.tenant_id", f"{SCHEMA}.warehouse.id"],
            name="fk_stock_count_warehouse",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_stock_count_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_stock_count_tenant_code"),
        schema=SCHEMA,
    )

    op.create_table(
        "stock_count_line",
        _id_column(),
        _tenant_column(),
        sa.Column("count_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("book_qty", sa.Integer(), nullable=False),
        sa.Column("counted_qty", sa.Integer(), nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "count_id"],
            [f"{SCHEMA}.stock_count.tenant_id", f"{SCHEMA}.stock_count.id"],
            name="fk_stock_count_line_count",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_stock_count_line_tenant_id_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "inventory_reconciliation",
        _id_column(),
        _tenant_column(),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column(
            "source",
            sa.String(length=32),
            server_default=sa.text("'platform'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'completed'"),
            nullable=False,
        ),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("mismatched", sa.Integer(), nullable=False),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            [f"{SCHEMA}.warehouse.tenant_id", f"{SCHEMA}.warehouse.id"],
            name="fk_inventory_reconciliation_warehouse",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_inventory_reconciliation_tenant_id_id"
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "inventory_reconciliation_item",
        _id_column(),
        _tenant_column(),
        sa.Column("reconciliation_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("local_qty", sa.Integer(), nullable=False),
        sa.Column("platform_qty", sa.Integer(), nullable=False),
        sa.Column("diff_qty", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reconciliation_id"],
            [
                f"{SCHEMA}.inventory_reconciliation.tenant_id",
                f"{SCHEMA}.inventory_reconciliation.id",
            ],
            name="fk_inventory_reconciliation_item_reconciliation",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_inventory_reconciliation_item_tenant_id_id"
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "inventory_opening_import",
        _id_column(),
        _tenant_column(),
        sa.Column("import_key", sa.String(length=128), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("succeeded", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column(
            "failures",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        _created_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_inventory_opening_import_tenant_id_id"
        ),
        sa.UniqueConstraint(
            "tenant_id", "import_key", name="uq_inventory_opening_import_tenant_key"
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "logistics_channel",
        _id_column(),
        _tenant_column(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("carrier", sa.String(length=200), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'active'"), nullable=False
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_logistics_channel_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_logistics_channel_tenant_name"),
        schema=SCHEMA,
    )

    op.create_table(
        "shipment",
        _id_column(),
        _tenant_column(),
        sa.Column("shipment_no", sa.String(length=64), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column(
            "ref_type", sa.String(length=32), server_default=sa.text("'manual'"), nullable=False
        ),
        sa.Column("ref_id", sa.Uuid(), nullable=True),
        sa.Column("tracking_no", sa.String(length=128), nullable=True),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'planned'"), nullable=False
        ),
        sa.Column("cost", sa.Numeric(18, 4), server_default=sa.text("0"), nullable=False),
        sa.Column("currency", sa.CHAR(3), server_default=sa.text("'CNY'"), nullable=False),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "channel_id"],
            [f"{SCHEMA}.logistics_channel.tenant_id", f"{SCHEMA}.logistics_channel.id"],
            name="fk_shipment_channel",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_shipment_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id", "shipment_no", name="uq_shipment_tenant_shipment_no"
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "shipment_item",
        _id_column(),
        _tenant_column(),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("planned_qty", sa.Integer(), nullable=False),
        sa.Column("packed_qty", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("carton_no", sa.String(length=64), nullable=True),
        _created_at_column(),
        sa.CheckConstraint(
            "planned_qty > 0 AND packed_qty >= 0 AND packed_qty <= planned_qty",
            name="ck_shipment_item_packed_qty",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shipment_id"],
            [f"{SCHEMA}.shipment.tenant_id", f"{SCHEMA}.shipment.id"],
            name="fk_shipment_item_shipment",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_shipment_item_tenant_id_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "tracking_event",
        _id_column(),
        _tenant_column(),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("happened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shipment_id"],
            [f"{SCHEMA}.shipment.tenant_id", f"{SCHEMA}.shipment.id"],
            name="fk_tracking_event_shipment",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_tracking_event_tenant_id_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_supply_tracking_event_tenant_shipment_time",
        "tracking_event",
        ["tenant_id", "shipment_id", "happened_at"],
        schema=SCHEMA,
    )

    # 租户隔离：ENABLE + FORCE RLS；未设租户上下文时 fail-closed 返回 0 行。
    # 池化连接在前一事务 set_config(..., true) 结束后 current_setting 返回空串 '' 而非 NULL，
    # 需先 NULLIF 转为 NULL 再转 uuid，避免 ''::uuid 报 invalid input syntax。
    for table in _TABLES:
        op.execute(f"ALTER TABLE {SCHEMA}.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {SCHEMA}.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {SCHEMA}.{table} "
            "USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)"
        )

    # 授予受限应用角色 DML 权限（仅当角色已存在；测试在迁移后创建角色时跳过）
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            GRANT USAGE ON SCHEMA {SCHEMA} TO app_user;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {SCHEMA}
              TO app_user;
            ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA}
              GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_user;
          END IF;
        END $$;
        """
    )
    # 账本 append-only：收回 UPDATE/DELETE，应用角色仅可追加与查询流水
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            REVOKE UPDATE, DELETE ON {SCHEMA}.inventory_ledger FROM app_user;
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table, schema=SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA}")
