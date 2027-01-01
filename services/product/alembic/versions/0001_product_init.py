"""product 初始表

Revision ID: 0001_product_init
Revises:
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_product_init"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "product"

_RLS_TABLES = (
    "development_project",
    "development_task",
    "sample",
    "review_record",
    "category",
    "attribute",
    "spu",
    "sku",
    "product_image",
    "channel_mapping",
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
        "development_project",
        _id_column(),
        _tenant_column(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("target_market", sa.String(length=100), nullable=True),
        sa.Column("target_platform", sa.String(length=50), nullable=True),
        sa.Column("target_cost", sa.Numeric(18, 4), nullable=True),
        sa.Column("target_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_development_project_tenant_id_id"
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_development_project_tenant_id",
        "development_project",
        ["tenant_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "development_task",
        _id_column(),
        _tenant_column(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("assignee_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'todo'"),
            nullable=False,
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            [f"{SCHEMA}.development_project.tenant_id", f"{SCHEMA}.development_project.id"],
            name="fk_development_task_project",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_development_task_tenant_id",
        "development_task",
        ["tenant_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_development_task_project_id",
        "development_task",
        ["project_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "sample",
        _id_column(),
        _tenant_column(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.String(length=50), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'requested'"),
            nullable=False,
        ),
        sa.Column("result", sa.String(length=500), nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            [f"{SCHEMA}.development_project.tenant_id", f"{SCHEMA}.development_project.id"],
            name="fk_sample_project",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_sample_tenant_id", "sample", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_product_sample_project_id", "sample", ["project_id"], schema=SCHEMA
    )

    op.create_table(
        "review_record",
        _id_column(),
        _tenant_column(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.String(length=500), nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            [f"{SCHEMA}.development_project.tenant_id", f"{SCHEMA}.development_project.id"],
            name="fk_review_record_project",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_review_record_tenant_id", "review_record", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_product_review_record_project_id", "review_record", ["project_id"], schema=SCHEMA
    )

    op.create_table(
        "category",
        _id_column(),
        _tenant_column(),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            [f"{SCHEMA}.category.tenant_id", f"{SCHEMA}.category.id"],
            name="fk_category_parent",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_category_tenant_id_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_category_tenant_id", "category", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_product_category_parent_id", "category", ["parent_id"], schema=SCHEMA
    )

    op.create_table(
        "attribute",
        _id_column(),
        _tenant_column(),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column(
            "required",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            [f"{SCHEMA}.category.tenant_id", f"{SCHEMA}.category.id"],
            name="fk_attribute_category",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_attribute_tenant_id", "attribute", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_product_attribute_category_id", "attribute", ["category_id"], schema=SCHEMA
    )

    op.create_table(
        "spu",
        _id_column(),
        _tenant_column(),
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            [f"{SCHEMA}.category.tenant_id", f"{SCHEMA}.category.id"],
            name="fk_spu_category",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_spu_tenant_code"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_spu_tenant_id_id"),
        schema=SCHEMA,
    )
    op.create_index("ix_product_spu_tenant_id", "spu", ["tenant_id"], schema=SCHEMA)
    op.create_index("ix_product_spu_category_id", "spu", ["category_id"], schema=SCHEMA)

    op.create_table(
        "sku",
        _id_column(),
        _tenant_column(),
        sa.Column("spu_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("barcode", sa.String(length=100), nullable=True),
        sa.Column(
            "spec",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "spu_id"],
            [f"{SCHEMA}.spu.tenant_id", f"{SCHEMA}.spu.id"],
            name="fk_sku_spu",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_sku_tenant_code"),
        schema=SCHEMA,
    )
    op.create_index("ix_product_sku_tenant_id", "sku", ["tenant_id"], schema=SCHEMA)
    op.create_index("ix_product_sku_spu_id", "sku", ["spu_id"], schema=SCHEMA)

    op.create_table(
        "product_image",
        _id_column(),
        _tenant_column(),
        sa.Column("spu_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column(
            "kind",
            sa.String(length=32),
            server_default=sa.text("'main'"),
            nullable=False,
        ),
        sa.Column(
            "sort",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "spu_id"],
            [f"{SCHEMA}.spu.tenant_id", f"{SCHEMA}.spu.id"],
            name="fk_product_image_spu",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_product_image_tenant_id", "product_image", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_product_product_image_spu_id", "product_image", ["spu_id"], schema=SCHEMA
    )

    op.create_table(
        "channel_mapping",
        _id_column(),
        _tenant_column(),
        sa.Column("spu_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=50), nullable=False),
        sa.Column(
            "channel_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "spu_id"],
            [f"{SCHEMA}.spu.tenant_id", f"{SCHEMA}.spu.id"],
            name="fk_channel_mapping_spu",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "spu_id",
            "platform",
            name="uq_channel_mapping_tenant_spu_platform",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_product_channel_mapping_tenant_id", "channel_mapping", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_product_channel_mapping_spu_id", "channel_mapping", ["spu_id"], schema=SCHEMA
    )

    # 租户隔离：ENABLE + FORCE RLS；未设租户上下文时 fail-closed 返回 0 行。
    # 池化连接在前一事务 set_config(..., true) 结束后 current_setting 返回空串 '' 而非 NULL，
    # 需先 NULLIF 转为 NULL 再转 uuid，避免 ''::uuid 报 invalid input syntax。
    for table in _RLS_TABLES:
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


def downgrade() -> None:
    for table in reversed(_RLS_TABLES):
        op.drop_table(table, schema=SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA}")
