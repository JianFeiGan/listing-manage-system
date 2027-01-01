"""platform 初始表

Revision ID: 0001_platform_init
Revises:
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_platform_init"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "platform"

_RLS_TABLES = (
    "platform_account",
    "shop",
    "credential",
    "authorization",
    "rate_limit_quota",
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
        "platform_account",
        _id_column(),
        _tenant_column(),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_platform_account_tenant_id_id"
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_platform_platform_account_tenant_id",
        "platform_account",
        ["tenant_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "shop",
        _id_column(),
        _tenant_column(),
        sa.Column("platform_account_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=True),
        sa.Column("marketplace", sa.String(length=100), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_shop_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "platform_account_id",
            "external_id",
            name="uq_shop_tenant_account_external",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "platform_account_id"],
            [f"{SCHEMA}.platform_account.tenant_id", f"{SCHEMA}.platform_account.id"],
            name="fk_shop_platform_account",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_platform_shop_tenant_id", "shop", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_platform_shop_platform_account_id",
        "shop",
        ["platform_account_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "credential",
        _id_column(),
        _tenant_column(),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("client_id_enc", sa.Text(), nullable=False),
        sa.Column("client_secret_enc", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        _created_at_column(),
        _updated_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "platform", name="uq_credential_tenant_platform"
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_platform_credential_tenant_id",
        "credential",
        ["tenant_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "authorization",
        _id_column(),
        _tenant_column(),
        sa.Column("shop_id", sa.Uuid(), nullable=False),
        sa.Column("access_token_enc", sa.Text(), nullable=False),
        sa.Column("refresh_token_enc", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        _created_at_column(),
        _updated_at_column(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "shop_id", name="uq_authorization_tenant_shop"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shop_id"],
            [f"{SCHEMA}.shop.tenant_id", f"{SCHEMA}.shop.id"],
            name="fk_authorization_shop",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_platform_authorization_tenant_id",
        "authorization",
        ["tenant_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_platform_authorization_shop_id",
        "authorization",
        ["shop_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "rate_limit_quota",
        _id_column(),
        _tenant_column(),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("shop_id", sa.Uuid(), nullable=True),
        sa.Column("endpoint", sa.String(length=200), nullable=False),
        sa.Column("window", sa.String(length=32), nullable=False),
        sa.Column("limit", sa.Integer(), nullable=False),
        sa.Column(
            "used",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        _created_at_column(),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rate_limit_quota_tenant_platform_endpoint",
        "rate_limit_quota",
        ["tenant_id", "platform", "endpoint"],
        schema=SCHEMA,
    )

    # 租户隔离：ENABLE + FORCE RLS；未设租户上下文时 fail-closed 返回 0 行。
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
