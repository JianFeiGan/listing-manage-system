"""product M1 字段扩展与 SPU 导入记录

Revision ID: 0002_product_m1_fields
Revises: 0001_product_init
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_product_m1_fields"
down_revision = "0001_product_init"
branch_labels = None
depends_on = None

SCHEMA = "product"


def upgrade() -> None:
    # SPU：多语言文案与价格/币种
    op.add_column(
        "spu",
        sa.Column(
            "i18n",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        schema=SCHEMA,
    )
    op.add_column(
        "spu", sa.Column("cost_price", sa.Numeric(18, 4), nullable=True), schema=SCHEMA
    )
    op.add_column(
        "spu", sa.Column("sale_price", sa.Numeric(18, 4), nullable=True), schema=SCHEMA
    )
    op.add_column(
        "spu",
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default=sa.text("'CNY'"),
            nullable=False,
        ),
        schema=SCHEMA,
    )

    # SKU：成本价/售价/币种
    op.add_column(
        "sku", sa.Column("cost_price", sa.Numeric(18, 4), nullable=True), schema=SCHEMA
    )
    op.add_column(
        "sku", sa.Column("sale_price", sa.Numeric(18, 4), nullable=True), schema=SCHEMA
    )
    op.add_column(
        "sku", sa.Column("currency", sa.String(length=3), nullable=True), schema=SCHEMA
    )

    op.create_table(
        "spu_import_record",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("import_key", sa.String(length=128), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("succeeded", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column(
            "failures",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_spu_import_record_tenant_id_id"
        ),
        sa.UniqueConstraint(
            "tenant_id", "import_key", name="uq_spu_import_record_tenant_key"
        ),
        schema=SCHEMA,
    )

    # 租户隔离：ENABLE + FORCE RLS；未设租户上下文时 fail-closed 返回 0 行
    op.execute(f"ALTER TABLE {SCHEMA}.spu_import_record ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {SCHEMA}.spu_import_record FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {SCHEMA}.spu_import_record "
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


def downgrade() -> None:
    op.drop_table("spu_import_record", schema=SCHEMA)
    op.drop_column("sku", "currency", schema=SCHEMA)
    op.drop_column("sku", "sale_price", schema=SCHEMA)
    op.drop_column("sku", "cost_price", schema=SCHEMA)
    op.drop_column("spu", "currency", schema=SCHEMA)
    op.drop_column("spu", "sale_price", schema=SCHEMA)
    op.drop_column("spu", "cost_price", schema=SCHEMA)
    op.drop_column("spu", "i18n", schema=SCHEMA)
