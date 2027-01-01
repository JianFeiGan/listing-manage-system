"""M2 权限码：supply 供应链

Revision ID: 0003_supply_permissions
Revises: 0002_m1_permissions
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_supply_permissions"
down_revision = "0002_m1_permissions"
branch_labels = None
depends_on = None

_PERMISSIONS = [
    ("supply:read", "查看供应链", "查看供应商、采购、库存与物流数据"),
    ("supply:write", "管理供应链", "管理供应商、采购、库存与物流数据"),
    ("supply:approve", "审批采购单", "审批采购单与库存调整"),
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

    # 回填既有租户的 tenant_admin 角色：自动拥有新增的 supply 权限码
    op.execute(
        """
        INSERT INTO identity.role_permission (tenant_id, role_id, permission_code)
        SELECT r.tenant_id, r.id, p.code
        FROM identity.role r
        CROSS JOIN (VALUES ('supply:read'), ('supply:write'), ('supply:approve')) AS p(code)
        WHERE r.code = 'tenant_admin'
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM identity.role_permission WHERE permission_code IN "
        "('supply:read', 'supply:write', 'supply:approve')"
    )
    op.execute(
        "DELETE FROM identity.permission WHERE code IN "
        "('supply:read', 'supply:write', 'supply:approve')"
    )
