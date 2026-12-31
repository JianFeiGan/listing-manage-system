"""shared schema 初始表（outbox）

Revision ID: 0001_shared_init
Revises:
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_shared_init"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "shared"


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")

    # 跨租户基础设施表：relay 需扫描全部租户的待投递事件，tenant_id 仅作元数据，
    # 因此不启用 RLS（租户隔离策略只针对 tenant_id 业务表）。
    op.create_table(
        "outbox",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("event_version", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_type", sa.String(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trace_id", sa.String(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", name="uq_shared_outbox_event_id"),
        schema=SCHEMA,
    )
    # relay 按 published_at IS NULL + occurred_at 顺序轮询待投递事件
    op.create_index(
        "ix_shared_outbox_pending",
        "outbox",
        ["published_at", "occurred_at"],
        schema=SCHEMA,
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
    op.drop_index("ix_shared_outbox_pending", table_name="outbox", schema=SCHEMA)
    op.drop_table("outbox", schema=SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA}")
