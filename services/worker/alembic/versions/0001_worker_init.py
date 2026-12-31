"""worker 初始表

Revision ID: 0001_worker_init
Revises:
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_worker_init"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "worker"


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")

    # 幂等去重表：同一 event_id 只成功处理一次
    op.create_table(
        "processed_event",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
        schema=SCHEMA,
    )

    # 失败次数表：记录事件尝试次数与最近一次错误
    op.create_table(
        "event_attempt",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
        schema=SCHEMA,
    )

    # 死信表：达到最大尝试次数后落库，供排查/重放
    op.create_table(
        "dead_letter",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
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
    for table in ("dead_letter", "event_attempt", "processed_event"):
        op.drop_table(table, schema=SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA}")
