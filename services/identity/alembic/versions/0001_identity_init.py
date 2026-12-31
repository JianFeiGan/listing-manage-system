"""identity 初始表与权限种子

Revision ID: 0001_identity_init
Revises:
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_identity_init"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "identity"

_RLS_TABLES = ("tenant_member", "role", "role_permission", "member_role", "audit_log")

_PERMISSIONS = [
    ("tenant:manage", "管理租户", "开通、禁用租户"),
    ("user:manage", "管理用户", "创建用户、维护成员"),
    ("role:manage", "管理角色", "创建角色并分配权限"),
    ("audit:read", "查看审计日志", "读取租户审计日志"),
]


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")

    op.create_table(
        "tenant",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", name="uq_tenant_slug"),
        schema=SCHEMA,
    )

    op.create_table(
        "user",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_user_email"),
        schema=SCHEMA,
    )

    op.create_table(
        "permission",
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("code"),
        schema=SCHEMA,
    )

    op.create_table(
        "tenant_member",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], [f"{SCHEMA}.tenant.id"]),
        sa.ForeignKeyConstraint(["user_id"], [f"{SCHEMA}.user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", name="uq_tenant_member_tenant_user"
        ),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_tenant_member_tenant_id_id"
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_identity_tenant_member_tenant_id", "tenant_member", ["tenant_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_identity_tenant_member_user_id", "tenant_member", ["user_id"], schema=SCHEMA
    )

    op.create_table(
        "role",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], [f"{SCHEMA}.tenant.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_role_tenant_code"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_role_tenant_id_id"),
        schema=SCHEMA,
    )
    op.create_index("ix_identity_role_tenant_id", "role", ["tenant_id"], schema=SCHEMA)

    op.create_table(
        "role_permission",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("permission_code", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "role_id"],
            [f"{SCHEMA}.role.tenant_id", f"{SCHEMA}.role.id"],
            name="fk_role_permission_role",
        ),
        sa.ForeignKeyConstraint(
            ["permission_code"], [f"{SCHEMA}.permission.code"]
        ),
        sa.PrimaryKeyConstraint("role_id", "permission_code"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_identity_role_permission_tenant_id",
        "role_permission",
        ["tenant_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "member_role",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "member_id"],
            [f"{SCHEMA}.tenant_member.tenant_id", f"{SCHEMA}.tenant_member.id"],
            name="fk_member_role_member",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "role_id"],
            [f"{SCHEMA}.role.tenant_id", f"{SCHEMA}.role.id"],
            name="fk_member_role_role",
        ),
        sa.PrimaryKeyConstraint("member_id", "role_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_identity_member_role_tenant_id",
        "member_role",
        ["tenant_id"],
        schema=SCHEMA,
    )

    op.create_table(
        "audit_log",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=100), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=True),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_identity_audit_log_tenant_id", "audit_log", ["tenant_id"], schema=SCHEMA
    )

    op.create_table(
        "platform_admin",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_platform_admin_email"),
        schema=SCHEMA,
    )

    # 邮箱唯一性不区分大小写
    op.execute(
        f'CREATE UNIQUE INDEX ix_user_email_lower ON {SCHEMA}."user" (lower(email))'
    )
    op.execute(
        'CREATE UNIQUE INDEX ix_platform_admin_email_lower '
        'ON identity."platform_admin" (lower(email))'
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

    # 审计日志 append-only：禁止 UPDATE / DELETE
    op.execute(
        f"""
        CREATE FUNCTION {SCHEMA}.audit_log_no_update() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        f"CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE "
        f"ON {SCHEMA}.audit_log FOR EACH ROW "
        f"EXECUTE FUNCTION {SCHEMA}.audit_log_no_update()"
    )

    permission_table = sa.table(
        "permission",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.Text),
        schema=SCHEMA,
    )
    op.bulk_insert(
        permission_table,
        [
            {"code": code, "name": name, "description": description}
            for code, name, description in _PERMISSIONS
        ],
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
    for table in (
        "platform_admin",
        "audit_log",
        "member_role",
        "role_permission",
        "role",
        "tenant_member",
        "permission",
        "user",
        "tenant",
    ):
        op.drop_table(table, schema=SCHEMA)
    op.execute(f"DROP FUNCTION IF EXISTS {SCHEMA}.audit_log_no_update()")
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA}")
