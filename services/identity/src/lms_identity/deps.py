from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header
from lms_shared.context import get_context, set_context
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
    current = CurrentUser(
        user_id=payload.sub,
        tenant_id=payload.tenant_id,
        permissions=tuple(payload.permissions),
    )
    # 把认证后的租户/用户写入请求上下文（中间件请求结束时重置回 None）
    ctx = get_context()
    if ctx is not None:
        set_context(replace(ctx, tenant_id=current.tenant_id, user_id=current.user_id))
    return current


def require_permission(code: str) -> Callable[[CurrentUser], CurrentUser]:
    """生成权限依赖：仅校验令牌 permissions claim，不调用 identity。"""

    def _check(current: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        if not current.has_permission(code):
            raise PermissionDeniedError(f"缺少权限: {code}")
        return current

    return _check
