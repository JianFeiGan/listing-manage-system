"""M1 权限码：product 与平台账号

Revision ID: 0002_m1_permissions
Revises: 0001_identity_init
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_m1_permissions"
down_revision = "0001_identity_init"
branch_labels = None
depends_on = None

_PERMISSIONS = [
    ("product:read", "查看商品", "查看产品开发与商品数据"),
    ("product:write", "管理商品", "管理产品开发与商品数据"),
    ("platform:read", "查看平台账号", "查看平台账号、店铺与授权状态"),
    ("platform:write", "管理平台账号", "管理平台账号、店铺、凭据与授权"),
]


def upgrade() -> None:
    for code, name, description in _PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO identity.permission (code, name, description) "
                "VALUES (:code, :name, :description) "
                "ON CONFLICT (code) DO NOTHING"
            ).bindparams(code=code, name=name, description=description)
        )

    # 回填既有租户的 tenant_admin 角色：自动拥有新增的 M1 权限码
    op.execute(
        """
        INSERT INTO identity.role_permission (tenant_id, role_id, permission_code)
        SELECT r.tenant_id, r.id, p.code
        FROM identity.role r
        CROSS JOIN (VALUES ('product:read'), ('product:write'),
                           ('platform:read'), ('platform:write')) AS p(code)
        WHERE r.code = 'tenant_admin'
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM identity.role_permission WHERE permission_code IN "
        "('product:read', 'product:write', "
        "'platform:read', 'platform:write')"
    )
    op.execute(
        "DELETE FROM identity.permission WHERE code IN "
        "('product:read', 'product:write', "
        "'platform:read', 'platform:write')"
    )
