from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header
from lms_shared.errors import PermissionDeniedError, UnauthenticatedError

from lms_identity.security import decode_token, parse_bearer_token


@dataclass(frozen=True)
class CurrentUser:
    """当前请求的租户用户（来自访问令牌 claim，不查库）。"""

    user_id: UUID
    tenant_id: UUID
    permissions: tuple[str, ...]

    def has_permission(self, code: str) -> bool:
        return code in self.permissions


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    """解析 Bearer 访问令牌并构建当前用户；拒绝刷新令牌与平台令牌。"""
    payload = decode_token(parse_bearer_token(authorization))
    if payload.type != "access" or payload.scope is not None or payload.tenant_id is None:
        raise UnauthenticatedError("需要有效的访问令牌")
    return CurrentUser(
        user_id=payload.sub,
        tenant_id=payload.tenant_id,
        permissions=tuple(payload.permissions),
    )


def require_permission(code: str) -> Callable[[CurrentUser], CurrentUser]:
    """生成权限依赖：仅校验令牌 permissions claim，不调用 identity。"""

    def _check(current: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        if not current.has_permission(code):
            raise PermissionDeniedError(f"缺少权限: {code}")
        return current

    return _check
